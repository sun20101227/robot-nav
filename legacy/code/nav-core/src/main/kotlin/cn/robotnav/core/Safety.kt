package cn.robotnav.core

import kotlin.math.abs
import kotlin.math.hypot

data class PoseObservation(val session:Long,val sequence:Long,val capturedMs:Long,val mapId:String,
    val calibrationId:String,val pose:Pose2,val reprojectionErrorPx:Double,
    val tagPixels:Double,val tagCount:Int,val valid:Boolean,val source:PoseSource=PoseSource.TAG)
/** In-process camera timestamps must use the same monotonic clock, not wall clock. */
class LocalizationGate(private val map:MapData,private val freshnessMs:Long=150) {
    init { require(freshnessMs in 20..1000) }
    private var session=0L
    private var sequence=-1L
    private var latest:PoseObservation?=null
    var rejection:String?="尚无定位"; private set
    fun resetSession(newSession:Long) {
        require(newSession>0); session=newSession; sequence=-1; latest=null; rejection="尚无定位"
    }
    fun accept(sample:PoseObservation,nowMs:Long):Boolean {
        fun reject(reason:String):Boolean { rejection=reason; latest=null; return false }
        if(nowMs<0 || sample.session!=session || session==0L) return reject("定位会话错误")
        if(sample.sequence<0 || sample.sequence<=sequence) return reject("定位重复或乱序")
        sequence=sample.sequence // poison frames cannot be retried with the same sequence
        if(sample.mapId!=map.mapId || sample.calibrationId!=map.calibrationId) return reject("地图或标定不匹配")
        if(!sample.valid || sample.capturedMs<0 || sample.capturedMs>nowMs || nowMs-sample.capturedMs>=freshnessMs)
            return reject("定位无效或过期")
        // Tag fixes are judged on image quality here; RTK fixes were already held to fix type, satellites, HDOP and
        // correction age by GnssDriver. Freshness, ordering and the jump test below apply to both.
        if(sample.source==PoseSource.TAG && (!sample.reprojectionErrorPx.isFinite() || sample.reprojectionErrorPx !in 0.0..2.0 ||
            !sample.tagPixels.isFinite() || sample.tagPixels<30 || sample.tagCount<1)) return reject("定位质量不足")
        val old=latest
        if(old!=null) {
            if(sample.capturedMs<=old.capturedMs) return reject("旧图像")
            val dt=(sample.capturedMs-old.capturedMs)/1000.0
            if(sample.pose.position.distance(old.pose.position)>0.05+0.3*dt ||
                abs(wrapAngle(sample.pose.yaw-old.pose.yaw))>0.09+0.6*dt) return reject("定位跳变")
        }
        latest=sample; rejection=null; return true
    }
    fun current(nowMs:Long):Pose2? {
        val p=latest ?: return null
        if(nowMs<p.capturedMs || nowMs-p.capturedMs>=freshnessMs) { latest=null; rejection="定位过期"; return null }
        return p.pose
    }
}
enum class SafetyState { DISARMED, ARMED, RUNNING, LOCKED }
data class SafetyInputs(val hardwareReady:Boolean,val localizationTrusted:Boolean,val distancesValid:Boolean,
    val minClearanceM:Double,val collision:Boolean=false,val emergencyStop:Boolean=false,val stopDistanceM:Double=0.5) {
    val safe:Boolean get()=hardwareReady && localizationTrusted && distancesValid &&
        minClearanceM.isFinite() && minClearanceM>stopDistanceM && !collision && !emergencyStop
}
/** Android request gate only; never replaces the MCU watchdog or physical emergency circuit. */
class MotionGate(private val maximumSpeed:Double=0.15,private val slowDistanceM:Double=0.8,private val slowSpeedMps:Double=0.08) {
    init { require(maximumSpeed>0 && maximumSpeed<=0.15 && slowDistanceM>0 && slowSpeedMps>0) }
    var state=SafetyState.DISARMED; private set
    var reason="上电未使能"; private set
    private var lastNow=-1L
    private var newestControl=-1L
    fun stop(message:String) { state=SafetyState.LOCKED; reason=message; newestControl=-1 }
    private fun validate(now:Long,input:SafetyInputs):Boolean {
        if(now<0 || now<lastNow) { stop("时钟异常"); return false }
        lastNow=now
        if(!input.safe) { stop("安全条件不满足"); return false }
        return true
    }
    fun clearFault(now:Long,input:SafetyInputs):Boolean {
        if(!validate(now,input)) return false
        state=SafetyState.DISARMED; reason="已清除，仍未布防"; newestControl=-1; return true
    }
    fun arm(now:Long,input:SafetyInputs):Boolean {
        if(!validate(now,input) || state!=SafetyState.DISARMED) return false
        state=SafetyState.ARMED; reason="等待本地启动"; return true
    }
    /** Caller must be a verified local physical-start event in real integration. */
    fun physicalStart(now:Long,input:SafetyInputs):Boolean {
        if(!validate(now,input) || state!=SafetyState.ARMED) return false
        state=SafetyState.RUNNING; reason="运行许可"; newestControl=now; return true
    }
    fun filter(request:MotionCommand,producedMs:Long,now:Long,input:SafetyInputs):MotionCommand {
        if(!validate(now,input) || state!=SafetyState.RUNNING) return MotionCommand.STOP
        if(now-newestControl>=200 || producedMs<0 || producedMs>now || now-producedMs>=150 || producedMs<newestControl) {
            stop("控制结果过期或乱序"); return MotionCommand.STOP
        }
        // Re-reading a cached result does not advance its original production timestamp.
        newestControl=producedMs
        // Protocol v2 per-axis limits: vx and vy each within +/-maximumSpeed (reverse and sideways allowed).
        if(abs(request.linearMps)>maximumSpeed || abs(request.lateralMps)>maximumSpeed || abs(request.angularRadps)>0.3) {
            stop("速度越界"); return MotionCommand.STOP
        }
        val cap=if(input.minClearanceM<=slowDistanceM) slowSpeedMps else maximumSpeed
        // Translation is capped as a vector so the direction of travel is kept.
        val planar=hypot(request.linearMps,request.lateralMps)
        if(planar<=cap) return request
        return MotionCommand(request.linearMps*cap/planar,request.angularRadps,request.lateralMps*cap/planar)
    }
}
