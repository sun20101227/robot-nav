package cn.robotnav.core

import kotlin.math.*
import kotlin.random.Random

/**
 * In-process stand-in for the ESP32 safety firmware (protocol v2). It mirrors the documented rules:
 * MCU-owned session, 250 ms command watchdog, STOP latches, CLEAR/ARM/START accepted only with the
 * remote-start key, an online and released wireless e-stop and fresh all-zero velocity, ultrasonic
 * lock at <=500 mm, 80 mm/s slow zone and a 100 mm/s envelope cap. Simulation only.
 */
class SimEsp32(val robot:RobotGeometry,seed:Int=1) {
    val session:Long=Random(seed).nextLong(1,0xffffffffL)
    var keyAllowed=true; var estopOnline=true; var estopReleased=true; var halReady=true
    var state=StatusFrame.STATE_LOCKED; private set
    var faults=0; private set
    private val parser=FrameParser()
    private var lastSeq=-1L
    private var lastVelocityMs=-1L
    private var lastZero=false
    private var statusSeq=0L
    private var lastStatusMs=Long.MIN_VALUE/2
    var commandLinear=0.0; private set
    var commandAngular=0.0; private set
    var commandLateral=0.0; private set
    var ranges=DoubleArray(WireProtocol.ULTRASONIC_COUNT) { 4.0 }; var rangesValid=true
    var bumperMask=0
    /** IMU stand-in: attitude from the terrain under the car, gyro yaw rate from the plant. */
    var imuValid=true; var pitchRad=0.0; var rollRad=0.0; var yawRateRadps=0.0
    val tiltLimitRad=0.175
    /** FL, FR, RL, RR counts as reported in STATUS. */
    val encoders=LongArray(WireProtocol.WHEEL_COUNT)
    private fun latch(bit:Int) { faults=faults or bit; state=StatusFrame.STATE_LOCKED; commandLinear=0.0; commandAngular=0.0; commandLateral=0.0 }
    private fun conditionsOk()= keyAllowed && estopOnline && estopReleased && halReady
    fun receive(bytes:ByteArray,nowMs:Long) {
        for(f in parser.feed(bytes)) {
            if(f.session!=session) { if(f.type==WireProtocol.STOP) latch(1); continue }
            if(f.sequence<=lastSeq) { if(f.type==WireProtocol.STOP) latch(1); continue }
            lastSeq=f.sequence
            when(f.type) {
                WireProtocol.STOP -> latch(1)
                WireProtocol.VELOCITY -> {
                    val c=WireProtocol.command(f) ?: continue
                    lastVelocityMs=nowMs; lastZero=c==MotionCommand.STOP
                    if(state==StatusFrame.STATE_RUNNING) { commandLinear=c.linearMps; commandAngular=c.angularRadps; commandLateral=c.lateralMps }
                }
                WireProtocol.CLEAR_REQUEST -> if(state==StatusFrame.STATE_LOCKED && conditionsOk() && rangesSafe()) { faults=0; state=StatusFrame.STATE_IDLE }
                WireProtocol.ARM_REQUEST -> if(state==StatusFrame.STATE_IDLE && freshZero(nowMs)) state=StatusFrame.STATE_ARMED
                WireProtocol.START_REQUEST -> if(state==StatusFrame.STATE_ARMED && conditionsOk() && freshZero(nowMs)) state=StatusFrame.STATE_RUNNING
            }
        }
    }
    private fun freshZero(now:Long)= lastZero && now-lastVelocityMs<250
    private fun rangesSafe()= rangesValid && bumperMask==0 && ranges.all { it>0.5 }
    /** Advance safety checks; returns the wheel command actually applied. */
    fun update(nowMs:Long):MotionCommand {
        if(state==StatusFrame.STATE_ARMED || state==StatusFrame.STATE_RUNNING) {
            if(nowMs-lastVelocityMs>=250) latch(2)
            else if(!conditionsOk()) latch(4)
            else if(!rangesValid) latch(8)
            else if(ranges.any { it<=0.5 }) latch(16)
            else if(bumperMask!=0) latch(0x2000)
            else if(!imuValid || abs(pitchRad)>tiltLimitRad || abs(rollRad)>tiltLimitRad) latch(0x4000)
        }
        if(state!=StatusFrame.STATE_RUNNING) return MotionCommand.STOP
        // Same rule as firmware SafetyCore::output: one factor scales all three components.
        val limit=if(ranges.any { it<=0.8 }) 0.08 else 0.1
        val e=robot.envelopeSpeed(commandLinear,commandAngular,commandLateral)
        val k=if(e>limit) limit/e else 1.0
        return MotionCommand(commandLinear*k,commandAngular*k,commandLateral*k)
    }
    fun statusBytes(nowMs:Long):ByteArray? {
        if(nowMs-lastStatusMs<50) return null
        lastStatusMs=nowMs
        var flags=0
        if(keyAllowed) flags=flags or StatusFrame.FLAG_REMOTE_START_KEY
        if(estopOnline) flags=flags or StatusFrame.FLAG_ESTOP_RX_ONLINE
        if(estopReleased) flags=flags or StatusFrame.FLAG_ESTOP_RELEASED
        if(halReady) flags=flags or StatusFrame.FLAG_HAL_READY
        if(imuValid) flags=flags or StatusFrame.FLAG_IMU_VALID
        fun mrad(r:Double)=if(imuValid) (r*1000).roundToInt().coerceIn(-32768,32767) else 0
        val mm=IntArray(WireProtocol.ULTRASONIC_COUNT) { (ranges[it]*1000).toInt().coerceIn(0,65535) }
        val status=StatusFrame(session,statusSeq++,state,flags,faults and 0xffff,mm,if(rangesValid) 0xff else 0,bumperMask,
            LongArray(WireProtocol.WHEEL_COUNT) { encoders[it].toInt().toLong() },nowMs and 0xffffffffL,
            mrad(pitchRad),mrad(rollRad),mrad(yawRateRadps))
        return WireProtocol.encode(StatusFrame.encode(status))
    }
}

/**
 * Ground truth vehicle: four mecanum wheels, body twist about the geometric centre with first-order actuator
 * lag, wheel encoders from inverse kinematics. lateralSlip < 1 makes sideways motion fall short of the
 * command while the encoders still count the full wheel motion (roller slip), like a real mecanum base.
 */
class RobotPlant(var pose:Pose2,val kinematics:MecanumKinematics=MecanumKinematics(),val ticksPerMetre:Double=2000.0,
    val lagS:Double=0.1,val lateralSlip:Double=1.0) {
    init { require(lateralSlip in 0.5..1.0) }
    var linear=0.0; private set
    var angular=0.0; private set
    var lateral=0.0; private set
    /** 1 = full grip; lower values move the body less than the wheels turn (0 = stuck, wheels spinning). */
    var traction=1.0
    private val wheelM=DoubleArray(WireProtocol.WHEEL_COUNT)
    val history=ArrayDeque<Pair<Long,Pose2>>()
    fun step(cmd:MotionCommand,dtS:Double,nowMs:Long) {
        val a=min(1.0,dtS/lagS)
        linear+=a*(cmd.linearMps-linear); angular+=a*(cmd.angularRadps-angular); lateral+=a*(cmd.lateralMps-lateral)
        val twist=MotionCommand(linear,angular,lateral)
        val k=traction.coerceIn(0.0,1.0)
        pose=integrateTwist(pose,MotionCommand(linear*k,angular*k,lateral*lateralSlip*k),dtS)
        kinematics.wheelSpeeds(twist).forEachIndexed { i,v -> wheelM[i]+=v*dtS }
        history.addLast(nowMs to pose); while(history.size>200) history.removeFirst()
    }
    /** Wheel counts FL, FR, RL, RR, wrapped to signed 32 bits like the MCU counters. */
    fun wheelTicks():LongArray = LongArray(WireProtocol.WHEEL_COUNT) { (wheelM[it]*ticksPerMetre).roundToLong().toInt().toLong() }
    fun poseAt(ms:Long):Pose2 = history.lastOrNull { it.first<=ms }?.second ?: pose
}

/** World with the planning map plus obstacles the map does not know about; ray-cast sensors. */
class SimWorld(var map:MapData,val unknown:MutableList<List<Vec2>> = mutableListOf()) {
    private fun allEdges()=edges(map.boundary)+map.obstacles.flatMap { edges(it) }+unknown.flatMap { edges(it) }
    /** Distance along the ray to the first edge, or maxRange. */
    fun ray(from:Vec2,angle:Double,maxRange:Double):Double {
        val dx=cos(angle); val dy=sin(angle); var best=maxRange
        for((a,b) in allEdges()) {
            val ex=b.x-a.x; val ey=b.y-a.y
            val den=dx*ey-dy*ex; if(abs(den)<1e-12) continue
            val t=((a.x-from.x)*ey-(a.y-from.y)*ex)/den
            val u=((a.x-from.x)*dy-(a.y-from.y)*dx)/den
            if(t>=0 && u in 0.0..1.0 && t<best) best=t
        }
        return best
    }
}

/** Eight ultrasonic channels on the footprint edge, protocol v2 order: FL, FR, RF, RR, BR, BL, LB, LF. */
fun simulatedRanges(world:SimWorld,robot:RobotGeometry,pose:Pose2):DoubleArray {
    val hw=robot.halfWidth; val front=robot.frontX; val rear=robot.rearX
    val xf=rear+0.75*(front-rear); val xr=rear+0.25*(front-rear)
    val mounts=listOf(Vec2(front,hw/2) to 0.0,Vec2(front,-hw/2) to 0.0,Vec2(xf,-hw) to -PI/2,Vec2(xr,-hw) to -PI/2,
        Vec2(rear,-hw/2) to PI,Vec2(rear,hw/2) to PI,Vec2(xr,hw) to PI/2,Vec2(xf,hw) to PI/2)
    return DoubleArray(WireProtocol.ULTRASONIC_COUNT) { i -> val (p,a)=mounts[i]; world.ray(pose.transform(p),pose.yaw+a,4.0) }
}

/** 360 degree lidar mounted at bodyMount; returns body-frame hit points (no hit = no point). */
fun simulatedLidar(world:SimWorld,pose:Pose2,bodyMount:Vec2,rays:Int=180,maxRange:Double=8.0):List<Vec2> {
    val origin=pose.transform(bodyMount); val out=ArrayList<Vec2>()
    for(i in 0 until rays) {
        val a=2*PI*i/rays; val r=world.ray(origin,pose.yaw+a,maxRange)
        if(r<maxRange-1e-6) out.add(Vec2(bodyMount.x+r*cos(a),bodyMount.y+r*sin(a)))
    }
    return out
}

/**
 * LD19 stand-in: ray-casts at the sensor's own angles (clockwise per LidarMount) and emits the vendor byte
 * format, so tests exercise the same parser and scan assembler as the real device. 456 points per turn
 * (38 packets), 3600 deg/s; no echo inside maxRange is reported as distance 0, like the real sensor.
 */
class SimLd19(val mount:LidarMount,val pointsPerRotation:Int=456,val speedDegPerS:Int=3600,val intensity:Int=200) {
    init { require(pointsPerRotation%Ld19.POINTS==0 && pointsPerRotation>=Ld19.POINTS*4) }
    private var timestamp=0
    /** Packets to drop (by index within the rotation), for loss tests. */
    var dropPackets:Set<Int> = emptySet()
    fun rotation(world:SimWorld,pose:Pose2):ByteArray {
        val step=36000.0/pointsPerRotation
        val origin=pose.transform(Vec2(mount.x,mount.y))
        val out=java.io.ByteArrayOutputStream()
        for(k in 0 until pointsPerRotation/Ld19.POINTS) {
            val pts=(0 until Ld19.POINTS).map { i ->
                val angleDeg=(k*Ld19.POINTS+i)*step/100.0
                val bodyAngle=(if(mount.clockwise) -angleDeg else angleDeg)*PI/180+mount.yawRad
                val r=world.ray(origin,pose.yaw+bodyAngle,mount.maxRangeM)
                (if(r>=mount.maxRangeM-1e-6) 0 else (r*1000).roundToInt().coerceIn(1,65535)) to intensity
            }
            val start=(k*Ld19.POINTS*step).roundToInt()%36000; val end=((k*Ld19.POINTS+Ld19.POINTS-1)*step).roundToInt()%36000
            timestamp=(timestamp+3)%30000
            if(k !in dropPackets) out.write(Ld19.encode(speedDegPerS,start,end,timestamp,pts))
        }
        return out.toByteArray()
    }
    /** Feeds one rotation's packets spread evenly over the turn ending at endMs, as a real serial stream arrives. */
    fun feed(driver:Ld19Driver,bytes:ByteArray,endMs:Long):List<LidarScan> {
        val n=bytes.size/Ld19.PACKET_SIZE; val periodMs=360_000L/speedDegPerS.coerceAtLeast(1)
        return (0 until n).flatMap { k ->
            driver.feed(bytes.copyOfRange(k*Ld19.PACKET_SIZE,(k+1)*Ld19.PACKET_SIZE),endMs-periodMs*(n-1-k)/n)
        }
    }
}

/**
 * Dual-antenna RTK receiver stand-in: emits GGA + THS for the true pose (main antenna position, baseline heading)
 * with noise, at rateHz. quality, correctionAgeS and satellites can be changed to inject float fixes, stale
 * corrections or poor sky view. Output is real NMEA text, so tests run the same parser as the receiver.
 */
class SimGnss(val config:GnssConfig,val rateHz:Int=10,var noiseM:Double=0.01,var headingNoiseDeg:Double=0.2,seed:Int=3) {
    init { require(rateHz in 1..20) }
    var quality=4; var satellites=24; var hdop=0.6; var correctionAgeS=1.0
    private val random=Random(seed)
    fun sentences(truth:Pose2,nowMs:Long):ByteArray {
        val m=truth.transform(config.mainAntenna)
        fun jitter(r:Double)=if(r>0) random.nextDouble(-r,r) else 0.0
        val p=Vec2(m.x+jitter(noiseM),m.y+jitter(noiseM))
        val (lat,lon)=config.frame.toGeo(p)
        fun dm(v:Double,degDigits:Int):String {
            val a=kotlin.math.abs(v); val d=floor(a).toInt(); val min=(a-d)*60
            return String.format(java.util.Locale.ROOT,"%0${degDigits}d%011.8f",d,min)
        }
        val t=(nowMs/1000.0)%86400; val hh=(t/3600).toInt(); val mm=((t%3600)/60).toInt(); val ss=t%60
        val time=String.format(java.util.Locale.ROOT,"%02d%02d%05.2f",hh,mm,ss)
        val heading=((90.0-truth.yaw*180/PI-config.headingOffsetDeg+jitter(headingNoiseDeg))%360+360)%360
        val gga=String.format(java.util.Locale.ROOT,"GNGGA,%s,%s,%s,%s,%s,%d,%02d,%.1f,12.300,M,8.500,M,%.1f,0001",
            time,dm(lat,2),if(lat>=0) "N" else "S",dm(lon,3),if(lon>=0) "E" else "W",quality,satellites,hdop,correctionAgeS)
        val ths=String.format(java.util.Locale.ROOT,"GNTHS,%.3f,A",heading)
        return (Nmea.sentence(ths)+Nmea.sentence(gga)).toByteArray(Charsets.US_ASCII)
    }
}

/** Tags visible to a forward camera (x forward in the mount frame), with optional pose noise. */
fun simulatedDetections(map:MapData,truth:Pose2,cameraId:String,mount:Pose3,capturedMs:Long,
    random:Random?=null,noiseM:Double=0.0,fovRad:Double=0.6,maxRangeM:Double=6.0):List<TagDetection> =
    simulatedTagDetections(map.tags,truth,cameraId,mount,capturedMs,random,noiseM,fovRad,maxRangeM)

fun simulatedTagDetections(tags:List<TagDefinition>,truth:Pose2,cameraId:String,mount:Pose3,capturedMs:Long,
    random:Random?=null,noiseM:Double=0.0,fovRad:Double=0.6,maxRangeM:Double=6.0):List<TagDetection> {
    val base=Pose3.fromRpy(truth.x,truth.y,0.0,0.0,0.0,truth.yaw)
    val camInv=base.compose(mount).inverse()
    return tags.mapNotNull { tag ->
        val camTag=camInv.compose(Pose3.of(tag))
        val x=camTag.t[0]; val y=camTag.t[1]; val z=camTag.t[2]
        val dist=sqrt(x*x+y*y+z*z)
        if(x<0.3 || dist>maxRangeM || atan2(hypot(y,z),x)>fovRad) return@mapNotNull null
        val noisy=if(random==null || noiseM<=0) camTag else Pose3(camTag.r,doubleArrayOf(
            x+random.nextDouble(-noiseM,noiseM),y+random.nextDouble(-noiseM,noiseM),z+random.nextDouble(-noiseM,noiseM)))
        TagDetection(tag.id,cameraId,noisy,400.0/dist,0.5,capturedMs)
    }
}

/** Couples NavigationLoop with the simulated MCU, vehicle and sensors on a deterministic clock. */
class SimHarness(val map:MapData,start:Pose2,val config:NavConfig=NavConfig(),seed:Int=7,
    val cameraMount:Pose3=Pose3.fromRpy(0.25,0.0,1.0,0.0,0.0,0.0),val lidarMount:Vec2=Vec2(0.2,0.0),
    /** true: lidar goes through LD19 bytes -> Ld19Driver (slower, end-to-end); false: direct body points. */
    val lidarViaLd19:Boolean=false) {
    val world=SimWorld(map)
    val mcu=SimEsp32(config.robot,seed)
    val plant=RobotPlant(start)
    var nowMs=1_000L; private set
    var cameraEnabled=true; var lidarEnabled=true; var serialConnected=true
    var cameraLatencyMs=60L; var noiseM=0.005
    /** A person wearing the follow badge (chest height 1.2 m); lidar sees them as a 0.36 m square. */
    var person:Vec2?=null
    /** When non-empty the person walks these points in a loop at personSpeedMps. */
    var personRoute:List<Vec2> = emptyList(); var personSpeedMps=0.08
    private var routeIndex=0
    private var personShape:List<Vec2>?=null
    private fun movePerson(dtS:Double) {
        val p=person
        if(p!=null && personRoute.isNotEmpty()) {
            val goal=personRoute[routeIndex%personRoute.size]; val d=p.distance(goal); val step=personSpeedMps*dtS
            person=if(d<=step) { routeIndex++; goal } else Vec2(p.x+(goal.x-p.x)*step/d,p.y+(goal.y-p.y)*step/d)
        }
        personShape?.let { world.unknown.remove(it) }
        personShape=person?.let { c -> listOf(Vec2(c.x-0.18,c.y-0.18),Vec2(c.x+0.18,c.y-0.18),Vec2(c.x+0.18,c.y+0.18),Vec2(c.x-0.18,c.y+0.18)) }
        personShape?.let { world.unknown.add(it) }
    }
    private val random=Random(seed)
    private val outbox=ArrayList<Byte>()
    val link=Esp32Link({ bytes -> if(serialConnected) { outbox.addAll(bytes.toList()); true } else false },config.robot)
    val estimator=PoseEstimator(LocalizationGate(map),Odometry(plant.ticksPerMetre,plant.kinematics))
    val nav=NavigationLoop(map,config,link,estimator,mapOf("front" to cameraMount))
    var maxEnvelopeSeen=0.0; private set
    val simLd19=SimLd19(LidarMount(lidarMount.x,lidarMount.y))
    /** Present when the site uses RTK (config.gnss); its knobs inject float fixes, stale corrections and so on. */
    val gnss=config.gnss?.let { SimGnss(it) }
    var gnssEnabled=true
    /** Ground slope under a world point: (rise per metre toward +x, toward +y) as angles in rad. Flat by default. */
    var terrain:(Vec2)->Pair<Double,Double> = { 0.0 to 0.0 }
    val ld19Driver=Ld19Driver(simLd19.mount,config.robot)
    fun step(dtMs:Long=50) {
        nowMs+=dtMs
        val applied=mcu.update(nowMs)
        plant.step(applied,dtMs/1000.0,nowMs)
        maxEnvelopeSeen=max(maxEnvelopeSeen,config.robot.envelopeSpeed(plant.linear,plant.angular,plant.lateral))
        plant.wheelTicks().copyInto(mcu.encoders)
        val (sx,sy)=terrain(plant.pose.position); val c=cos(plant.pose.yaw); val s=sin(plant.pose.yaw)
        mcu.pitchRad=sx*c+sy*s; mcu.rollRad=-sx*s+sy*c; mcu.yawRateRadps=plant.angular
        movePerson(dtMs/1000.0)
        mcu.ranges=simulatedRanges(world,config.robot,plant.pose)
        if(serialConnected) mcu.statusBytes(nowMs)?.let { nav.onSerialBytes(it,nowMs) }
        if(cameraEnabled && nowMs%100==0L) {
            val captured=nowMs-cameraLatencyMs
            val badge=person?.let { listOf(TagDefinition(config.follow.tagId,0.10,it.x,it.y,1.2,0.0,0.0,0.0)) } ?: emptyList()
            nav.onCameraDetections(simulatedTagDetections(map.tags+badge,plant.poseAt(captured),"front",cameraMount,captured,random,noiseM),nowMs)
        }
        val g=gnss
        if(g!=null && gnssEnabled && nowMs%(1000L/g.rateHz)==0L) nav.onGnssBytes(g.sentences(plant.pose,nowMs),nowMs)
        if(lidarEnabled && nowMs%100==0L) {
            if(lidarViaLd19) simLd19.feed(ld19Driver,simLd19.rotation(world,plant.pose),nowMs).forEach { nav.onLidar(it) }
            else nav.onLidar(LidarScan(simulatedLidar(world,plant.pose,lidarMount),nowMs))
        }
        nav.tick(nowMs)
        if(outbox.isNotEmpty()) { mcu.receive(outbox.toByteArray(),nowMs); outbox.clear() }
    }
    fun run(ms:Long,until:()->Boolean={false}):Boolean {
        val end=nowMs+ms
        while(nowMs<end) { step(); if(until()) return true }
        return false
    }
}

/**
 * Outdoor demonstration site (a 40 x 30 m patch of a school playground) for RTK localisation: no tags; two
 * basketball posts, an equipment shed and a no-go strip along the running track drawn as obstacles. The origin
 * coordinates are placeholders until the real playground is surveyed.
 */
fun simPlaygroundMap(extra:List<List<Vec2>> = emptyList()):MapData {
    fun box(x0:Double,y0:Double,x1:Double,y1:Double)=listOf(Vec2(x0,y0),Vec2(x1,y0),Vec2(x1,y1),Vec2(x0,y1))
    return MapData(1,"SIM-PLAYGROUND-40x30","SIM-PLAYGROUND-RTK",true,0.1,box(0.0,0.0,40.0,30.0),
        listOf(box(9.7,14.7,10.3,15.3),box(29.7,14.7,30.3,15.3),box(18.0,22.0,22.0,25.0),box(0.5,27.0,39.5,29.5))+extra,
        VehicleConfig(0.35,0.1,0.1,0.3,0.1),emptyList())
}
val SIM_PLAYGROUND_FRAME=LocalFrame(31.2304,121.4737)
fun simPlaygroundGnss()=GnssConfig(SIM_PLAYGROUND_FRAME,mainAntenna=Vec2(-0.25,0.0),headingOffsetDeg=0.0)

/**
 * Demonstration hall for the PC simulator and the closed-loop checks: 10 x 8 m, a 1 x 3 m block,
 * tags every 1.5 m (localisation stops the car when no tag is seen for 300 ms).
 */
fun simHallMap(extra:List<List<Vec2>> = emptyList()):MapData {
    fun box(x0:Double,y0:Double,x1:Double,y1:Double)=listOf(Vec2(x0,y0),Vec2(x1,y0),Vec2(x1,y1),Vec2(x0,y1))
    val tags=mutableListOf<TagDefinition>(); var id=0
    fun tag(x:Double,y:Double)=tags.add(TagDefinition(id++,0.16,x,y,0.8,0.0,0.0,0.0))
    for(y in listOf(1.0,2.5,4.0,5.5,7.0)) { tag(0.05,y); tag(9.95,y) }
    for(y in listOf(3.0,4.0,5.0)) { tag(4.45,y); tag(5.55,y) }
    for(x in listOf(1.0,2.5,4.0,5.0,6.0,7.5,9.0)) { tag(x,0.05); tag(x,7.95) }
    tag(5.0,2.45); tag(5.0,5.55)
    return MapData(1,"SIM-HALL-10x8","SIM-HALL-CAL",true,0.05,box(0.0,0.0,10.0,8.0),
        listOf(box(4.5,2.5,5.5,5.5))+extra,VehicleConfig(0.35,0.1,0.1,0.3,0.1),tags)
}
