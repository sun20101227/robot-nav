package cn.robotnav.core

import kotlin.math.*

/** Rigid 3D transform, rotation row-major. Pose3 a.compose(b) = T_a * T_b. */
class Pose3(val r:DoubleArray,val t:DoubleArray) {
    init { require(r.size==9 && t.size==3 && r.all { it.isFinite() } && t.all { it.isFinite() }) }
    fun compose(o:Pose3):Pose3 {
        val m=DoubleArray(9); val v=DoubleArray(3)
        for(i in 0..2) {
            for(j in 0..2) m[3*i+j]=r[3*i]*o.r[j]+r[3*i+1]*o.r[3+j]+r[3*i+2]*o.r[6+j]
            v[i]=r[3*i]*o.t[0]+r[3*i+1]*o.t[1]+r[3*i+2]*o.t[2]+t[i]
        }
        return Pose3(m,v)
    }
    fun inverse():Pose3 {
        val m=DoubleArray(9) { r[3*(it%3)+it/3] }
        val v=DoubleArray(3) { i -> -(m[3*i]*t[0]+m[3*i+1]*t[1]+m[3*i+2]*t[2]) }
        return Pose3(m,v)
    }
    val yaw get()= atan2(r[3],r[0])
    /** Angle between this frame's z axis and the parent z axis (0 = level). */
    val tilt get()= acos(r[8].coerceIn(-1.0,1.0))
    fun planar()=Pose2(t[0],t[1],yaw)
    companion object {
        /** R = Rz(yaw) * Ry(pitch) * Rx(roll), matching TagDefinition. */
        fun fromRpy(x:Double,y:Double,z:Double,roll:Double,pitch:Double,yaw:Double):Pose3 {
            val cr=cos(roll); val sr=sin(roll); val cp=cos(pitch); val sp=sin(pitch); val cy=cos(yaw); val sy=sin(yaw)
            return Pose3(doubleArrayOf(
                cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr,
                sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr,
                -sp, cp*sr, cp*cr), doubleArrayOf(x,y,z))
        }
        fun of(tag:TagDefinition)=fromRpy(tag.x,tag.y,tag.z,tag.roll,tag.pitch,tag.yaw)
    }
}

/**
 * One AprilTag detection already converted by the detector adapter into T_cam_tag using the same
 * axis conventions as TagDefinition and the camera mount (the adapter owns detector-specific axes).
 */
data class TagDetection(val tagId:Int,val cameraId:String,val camTag:Pose3,val pixels:Double,
    val reprojectionErrorPx:Double,val capturedMs:Long)

data class SolveResult(val observation:PoseObservation?,val rejection:String?)

/** T_map_base = T_map_tag * inv(T_cam_tag) * inv(T_base_cam), projected to the ground plane and fused. */
class TagPoseSolver(private val map:MapData,private val cameras:Map<String,Pose3>,
    private val maxHeightM:Double=0.15,private val maxTiltRad:Double=0.20,
    private val outlierM:Double=0.10,private val outlierRad:Double=0.12) {
    private val tags=map.tags.associateBy { it.id }
    fun solve(detections:List<TagDetection>,session:Long,sequence:Long):SolveResult {
        if(detections.isEmpty()) return SolveResult(null,"未检测到标签")
        data class Estimate(val pose:Pose2,val weight:Double,val d:TagDetection)
        val estimates=detections.mapNotNull { d ->
            val tag=tags[d.tagId] ?: return@mapNotNull null
            val mount=cameras[d.cameraId] ?: return@mapNotNull null
            if(!d.pixels.isFinite() || !d.reprojectionErrorPx.isFinite() || d.pixels<=0) return@mapNotNull null
            val base=Pose3.of(tag).compose(d.camTag.inverse()).compose(mount.inverse())
            if(abs(base.t[2])>maxHeightM || base.tilt>maxTiltRad) return@mapNotNull null
            Estimate(base.planar(),d.pixels/(1+d.reprojectionErrorPx),d)
        }
        if(estimates.isEmpty()) return SolveResult(null,"标签未登记、相机未标定或姿态不合理")
        fun mean(es:List<Estimate>):Pose2 {
            val w=es.sumOf { it.weight }
            val yaw=atan2(es.sumOf { it.weight*sin(it.pose.yaw) },es.sumOf { it.weight*cos(it.pose.yaw) })
            return Pose2(es.sumOf { it.weight*it.pose.x }/w,es.sumOf { it.weight*it.pose.y }/w,yaw)
        }
        // Robust centre: the estimate closest to all others (a single bad tag cannot drag it away).
        val centre=estimates.minByOrNull { e -> estimates.sumOf { it.pose.position.distance(e.pose.position) } }!!.pose
        val kept=estimates.filter { it.pose.position.distance(centre.position)<=outlierM && abs(wrapAngle(it.pose.yaw-centre.yaw))<=outlierRad }
        if(kept.isEmpty() || (estimates.size>1 && kept.size*2<=estimates.size)) return SolveResult(null,"多标签结果不一致")
        val fused=mean(kept)
        return SolveResult(PoseObservation(session,sequence,kept.maxOf { it.d.capturedMs },map.mapId,map.calibrationId,fused,
            kept.maxOf { it.d.reprojectionErrorPx },kept.maxOf { it.d.pixels },kept.size,true),null)
    }
}

/**
 * Four-wheel mecanum odometry from the STATUS encoders (FL, FR, RL, RR; signed 32-bit counters that may wrap).
 * Roller slip makes lateral motion less trustworthy than forward motion, which is why the estimator only
 * bridges short gaps between camera fixes.
 */
class Odometry(private val ticksPerMetre:Double,private val kinematics:MecanumKinematics=MecanumKinematics()) {
    init { require(ticksPerMetre.isFinite() && ticksPerMetre>0) }
    private data class Sample(val ms:Long,val pose:Pose2)
    private var last:LongArray?=null
    private var pose=Pose2(0.0,0.0,0.0)
    private val history=ArrayDeque<Sample>()
    /** Changes whenever the odometry frame restarts; poses from different epochs must never be combined. */
    var epoch=0; private set
    fun reset() { last=null; pose=Pose2(0.0,0.0,0.0); history.clear(); epoch++ }
    private var lastMs=0L; private var lastYawRate:Double?=null
    /**
     * yawRateRadps: gyro yaw rate (CCW +) when the IMU is valid. Rotation then comes from the gyro (trapezoid
     * over the report interval) instead of the wheels, whose rollers slip most when turning.
     */
    fun feed(encoders:LongArray,ms:Long,yawRateRadps:Double?=null) {
        require(encoders.size==WireProtocol.WHEEL_COUNT)
        val prev=last; val prevRate=lastYawRate; val prevMs=lastMs
        lastYawRate=yawRateRadps?.takeIf { it.isFinite() }; lastMs=ms
        if(prev!=null) {
            // Differences are taken modulo 2^32 so a counter wrap is an ordinary small step.
            val d=DoubleArray(encoders.size) { (encoders[it]-prev[it]).toInt()/ticksPerMetre }
            // A counter jump larger than 0.2 m between reports is treated as a reset.
            if(d.any { abs(it)>0.2 }) { reset(); last=encoders.copyOf(); history.addLast(Sample(ms,pose)); return }
            val wheel=kinematics.twist(d)
            val gyro=if(prevRate!=null && lastYawRate!=null && ms>prevMs && ms-prevMs<=200) (prevRate+lastYawRate!!)/2*(ms-prevMs)/1000.0 else null
            pose=integrateTwist(pose,if(gyro==null) wheel else wheel.copy(angularRadps=gyro),1.0)
        }
        last=encoders.copyOf()
        if(history.isNotEmpty() && ms<history.last().ms) { reset(); return }
        history.addLast(Sample(ms,pose))
        while(history.size>2 && ms-history.first().ms>3000) history.removeFirst()
    }
    val latest:Pose2? get()= history.lastOrNull()?.pose
    val latestMs:Long? get()= history.lastOrNull()?.ms
    /** Nearest recorded pose not later than ms (no extrapolation). */
    fun at(ms:Long):Pose2? = history.lastOrNull { it.ms<=ms }?.pose
}

/**
 * Camera fixes anchor the estimate; encoder odometry bridges the gap between frames, but only for a
 * short time and distance. Beyond either bound the pose is invalid and the vehicle must stop.
 */
/**
 * Compares wheel odometry with absolute fixes (tags or RTK) over a short window. Wheels turning while the body
 * stays put means the car is stuck or spinning on loose ground (grass, sand); that is a stop condition. The
 * body/wheel travel ratio below 1 is wheel slip, reported for tuning (not a stop by itself).
 * Net displacements are compared (not path sums), so fix noise does not accumulate and turning on the spot
 * never looks like slip.
 */
class SlipMonitor(val stuckWheelM:Double=0.15,val stuckBodyM:Double=0.03,val ratioMinWheelM:Double=0.3,val windowMs:Long=4000) {
    private data class Sample(val ms:Long,val absolute:Vec2,val odom:Vec2)
    private val samples=ArrayDeque<Sample>()
    private var epoch=Int.MIN_VALUE
    var stuck=false; private set
    /** Body travel / wheel travel over the window (1 = no slip); null until the wheels have moved enough. */
    var ratio:Double?=null; private set
    fun reset() { samples.clear(); stuck=false; ratio=null }
    fun add(ms:Long,absolute:Pose2,odom:Pose2?,odomEpoch:Int) {
        if(odom==null) return
        if(odomEpoch!=epoch) { reset(); epoch=odomEpoch }
        samples.addLast(Sample(ms,absolute.position,odom.position))
        while(samples.size>2 && ms-samples.first().ms>windowMs) samples.removeFirst()
        val a=samples.first(); val b=samples.last()
        // Stuck: walking back from the newest fix, the longest stretch where the body stayed put; did the
        // wheels turn far within it? (Earlier normal driving in the window must not hide a fresh stall.)
        var stillWheel=0.0
        for(i in samples.indices.reversed()) {
            if(samples[i].absolute.distance(b.absolute)>stuckBodyM) break
            stillWheel=max(stillWheel,samples[i].odom.distance(b.odom))
        }
        stuck=stillWheel>=stuckWheelM
        val wheel=a.odom.distance(b.odom)
        ratio=if(wheel>=ratioMinWheelM) a.absolute.distance(b.absolute)/wheel else null
    }
}

class PoseEstimator(val gate:LocalizationGate,val odometry:Odometry?,
    private val maxBridgeMs:Long=300,private val maxBridgeM:Double=0.05) {
    private var anchor:Pose2?=null; private var anchorMs=0L; private var anchorOdom:Pose2?=null; private var anchorEpoch=-1
    var rejection:String?="尚无定位"; private set
    val slip=SlipMonitor()
    fun reset() { anchor=null; anchorOdom=null; rejection="尚无定位" }
    fun accept(obs:PoseObservation,nowMs:Long):Boolean {
        if(!gate.accept(obs,nowMs)) { rejection=gate.rejection; anchor=null; return false }
        anchor=obs.pose; anchorMs=obs.capturedMs; anchorOdom=odometry?.at(obs.capturedMs); anchorEpoch=odometry?.epoch ?: -1; rejection=null
        slip.add(obs.capturedMs,obs.pose,anchorOdom,anchorEpoch)
        return true
    }
    fun current(nowMs:Long):Pose2? {
        val a=anchor ?: return null.also { rejection=rejection ?: "尚无定位" }
        if(nowMs<anchorMs) { reset(); rejection="时钟异常"; return null }
        val odo=odometry; val base=anchorOdom; val now=odo?.latest
        if(odo==null || base==null || now==null) {
            // No encoders yet: only the camera gate's own freshness window applies.
            return gate.current(nowMs) ?: null.also { rejection=gate.rejection; anchor=null }
        }
        if(nowMs-anchorMs>maxBridgeMs) { anchor=null; rejection="定位过期（递推超过 ${maxBridgeMs} ms）"; return null }
        if(odo.epoch!=anchorEpoch) { anchor=null; rejection="里程计重置，需要新的标签定位"; return null }
        val delta=base.inverse().compose(now)
        if(delta.position.distance(Vec2(0.0,0.0))>maxBridgeM) { anchor=null; rejection="定位过期（递推超过 ${maxBridgeM} m）"; return null }
        return a.compose(delta)
    }
}
