package cn.robotnav.core

import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

data class NavConfig(val robot:RobotGeometry=RobotGeometry(),val thresholds:ClearanceThresholds=ClearanceThresholds(),
    val planner:PlannerConfig=PlannerConfig(),val tracker:TrackerConfig=TrackerConfig(),
    val stallMs:Long=200,val startTimeoutMs:Long=1500,val rolloutS:Double=1.5,val planningExtraMarginM:Double=0.08,
    val pathLookaheadM:Double=1.5,val manualEnabled:Boolean=false,val manualInputTtlMs:Long=300,
    val driveMode:DriveMode=DriveMode.HOLONOMIC,val follow:FollowConfig=FollowConfig(),
    /** Outdoor site: RTK receiver installation and acceptance rules; null indoors (tags only). */
    val gnss:GnssConfig?=null,
    /** Attitude limits (the top-heavy screen): slow down from slowRad, lock from lockRad; the MCU locks at 10 deg. */
    val tilt:TiltConfig=TiltConfig()) {
    init { require(stallMs in 50..1000 && startTimeoutMs in 200..10_000 && rolloutS in 0.0..5.0 && planningExtraMarginM>=0 && pathLookaheadM in 0.0..5.0 && manualInputTtlMs in 50..1000) }
    /**
     * Planning keeps every mapped obstacle beyond the stop threshold (plus a tracking allowance);
     * otherwise the live stop rule would halt the car next to walls it was told to pass.
     */
    val planningRobot get()= robot.copy(marginM=max(robot.marginM,thresholds.stopM+planningExtraMarginM))
}

data class TiltConfig(val imuRequired:Boolean=true,val slowRad:Double=0.07,val lockRad:Double=0.122,val slowSpeedMps:Double=0.05) {
    init { require(slowRad>0 && lockRad>slowRad && lockRad<0.175 && slowSpeedMps in 0.01..0.1) }
}

enum class NavState { IDLE, PLANNING, READY, STARTING, RUNNING, PAUSED, ARRIVED, LOCKED }

/**
 * A planning request detached from the control lock: run() may take seconds on a tablet and must not
 * block heartbeats or stop requests. Its result is applied only if nothing changed meanwhile.
 */
class PlanJob internal constructor(private val planner:PathPlanner,val pose:Pose2,val goal:Vec2,val yaw:Double?) {
    @Volatile var cancelled=false; internal set
    fun run():PathPlan = planner.plan(pose,goal,yaw) { cancelled }
}

data class NavSnapshot(val state:NavState,val reason:String,val pose:Pose2?,val target:Vec2?,val targetYaw:Double?,
    val path:List<Pose2>,val command:MotionCommand,val faults:List<String>,val mapRevision:Int,
    val minClearanceM:Double?,val statusFresh:Boolean,val mcuState:Int?,val mcuFlags:Int?,
    val blockingPoints:List<Vec2>,val localization:String?,val manual:Boolean,val follow:Boolean=false,val followTarget:Vec2?=null,
    /** Body/wheel travel ratio from SlipMonitor (1 = no slip), null until enough travel. */
    val slipRatio:Double?=null)

/**
 * The single authoritative navigation runtime (tablet and PC simulator share it).
 * Not thread-safe: the owner serialises all calls on one control thread.
 * Every lock stops output; nothing here ever resumes motion without an explicit start().
 */
class NavigationLoop(initialMap:MapData,val config:NavConfig,val link:Esp32Link,val estimator:PoseEstimator,
    cameras:Map<String,Pose3> = emptyMap()) {
    var map=initialMap; private set
    var mapRevision=0; private set
    /** Obstacles beyond this index were drawn by an operator and may be removed again. */
    val baseObstacleCount=initialMap.obstacles.size
    private var activeJob:PlanJob?=null
    private val cameraMounts=cameras
    private var solver=TagPoseSolver(map,cameras)
    private var checker=FootprintChecker(map,config.planningRobot)
    private fun plannerFor(m:MapData,c:FootprintChecker):PathPlanner = when(config.driveMode) {
        DriveMode.HOLONOMIC -> HolonomicPlanner(m,config.planningRobot,config.planner,c)
        DriveMode.DIFFERENTIAL -> HybridPlanner(m,config.planningRobot,config.planner,c)
    }
    private var planner=plannerFor(map,checker)
    private val tracker:PathTracker=when(config.driveMode) {
        DriveMode.HOLONOMIC -> HolonomicTracker(config.robot,config.tracker)
        DriveMode.DIFFERENTIAL -> RegulatedPurePursuit(config.robot,config.tracker)
    }
    private val policy=ClearancePolicy(config.robot,config.thresholds)
    private val gate=MotionGate(maximumSpeed=config.robot.maxEnvelopeSpeedMps,slowDistanceM=config.thresholds.slowM,slowSpeedMps=config.thresholds.slowSpeedMps)

    var state=NavState.LOCKED; private set
    var reason="服务启动后锁定；请人工清锁"; private set
    var target:Vec2?=null; private set
    var targetYaw:Double?=null; private set
    var path:List<TrajectoryPoint> = emptyList(); private set
    private val faults=linkedSetOf<String>()
    private var command=MotionCommand.STOP
    private var lastTick:Long?=null
    private var startedAt=0L
    private var epoch=link.sessionEpoch
    /** One sequence for every pose source: the gate rejects anything not newer than what it accepted. */
    private var observationSequence=0L
    private val gnssDriver=config.gnss?.let { GnssDriver(it,initialMap) }
    private var lastClearance:Double?=null
    private var blocking:List<Vec2> = emptyList()
    private var lastLidar:LidarScan?=null
    var manual=false; private set
    /** Escort mode (FollowConfig): drive toward the badge wearer instead of a planned path. */
    var follow=false; private set
    var followTarget:FollowTarget?=null; private set
    private val followController=FollowController(config.robot,config.follow)
    private var manualCommand=MotionCommand.STOP
    private var manualAt=Long.MIN_VALUE/2
    private var runtimeChecker=FootprintChecker(map,config.robot,checker.field)

    init {
        estimator.gate.resetSession(1)
        require(initialMap.tags.none { it.id==config.follow.tagId }) { "跟随胸牌编号不能与地图标签重复" }
    }

    companion object {
        /** Firmware Fault bits (safety.hpp), in bit order. */
        private val MCU_FAULTS=listOf("上电锁定","会话变化","收到停止命令","控制指令超时","测距无效或过期","净距不足",
            "硬件未就绪","急停按下","驱动故障","串口协议错误","速度越限","遥控启动钥匙关闭","无线急停接收器离线","碰撞开关触发",
            "车体倾斜或姿态传感器失效")
        fun mcuFaultText(bits:Int):String {
            val names=MCU_FAULTS.indices.filter { bits and (1 shl it)!=0 }.map { MCU_FAULTS[it] }
            val unknown=bits and ((1 shl MCU_FAULTS.size)-1).inv()
            return (names+(if(unknown!=0) listOf("未知故障位 0x%04x".format(unknown)) else emptyList())).joinToString("、")
        }
        /** A drawn obstacle resolves the fault when it covers every blocking point to within this distance. */
        const val OBSTACLE_COVER_M=0.25
        val FAULTS=mapOf("obstacle" to "发现未知障碍","localization" to "定位无效或过期","sensor" to "测距无效或过期",
            "communication" to "控制通信超时","estop" to "急停触发")
    }

    // ---------- inputs ----------
    fun onSerialBytes(bytes:ByteArray,nowMs:Long) {
        for(s in link.feed(bytes,nowMs)) estimator.odometry?.feed(s.encoders,nowMs,if(s.imuValid) s.yawRateMradps/1000.0 else null)
    }
    fun onSerialDisconnected() { link.disconnect(); estimator.odometry?.reset() }
    /** Detections from one camera frame (all share a capture time). */
    fun onCameraDetections(detections:List<TagDetection>,nowMs:Long):String? {
        val (badges,mapTags)=detections.partition { it.tagId==config.follow.tagId }
        val result=solver.solve(mapTags,1,++observationSequence)
        val obs=result.observation
        if(obs!=null) estimator.accept(obs,nowMs)
        // The badge is located with the freshest pose, so it lands in the map frame.
        badges.firstOrNull()?.let { locateBadge(it,nowMs) }
        return if(obs==null) result.rejection else estimator.rejection
    }
    private fun locateBadge(d:TagDetection,nowMs:Long) {
        val mount=cameraMounts[d.cameraId] ?: return
        val pose=estimator.current(nowMs) ?: return
        val body=mount.compose(d.camTag).t
        if(!body[0].isFinite() || !body[1].isFinite()) return
        followTarget=FollowTarget(pose.transform(Vec2(body[0],body[1])),d.capturedMs)
    }
    fun onLidar(scan:LidarScan) { lastLidar=scan }
    /** Raw NMEA bytes from the RTK receiver (ignored when no GnssConfig is set). */
    fun onGnssBytes(bytes:ByteArray,nowMs:Long) {
        val driver=gnssDriver ?: return
        for(obs in driver.feed(bytes,nowMs,1) { ++observationSequence }) estimator.accept(obs,nowMs)
    }
    /** Why the pose is unavailable, including the RTK receiver's own reason when it is the source. */
    private fun localizationReason()=listOfNotNull(estimator.rejection,gnssDriver?.rejection).distinct().joinToString("；")

    // ---------- operator actions ----------
    fun selectTarget(point:Vec2,yaw:Double?=null) {
        cancelPlan(); path=emptyList(); tracker.reset()
        if(state==NavState.LOCKED) { reason="保持锁定，请先解除原因并人工清锁"; return }
        if(state==NavState.RUNNING || state==NavState.STARTING) { lock("运行中更换目标，先停车"); return }
        state=NavState.IDLE
        if(yaw!=null && !yaw.isFinite()) { target=null; reason="目标朝向无效"; return }
        target=point; targetYaw=yaw; reason="目标已选择，请规划路径"
    }
    /** Synchronous planning (tests, simple callers): begin + run + finish on the calling thread. */
    fun plan(currentPose:Pose2?=null,nowMs:Long?=null):Boolean {
        val job=beginPlan(currentPose,nowMs) ?: return false
        return finishPlan(job,job.run())
    }
    /** Validate and enter PLANNING; the caller runs the job off the control lock, then calls finishPlan. */
    fun beginPlan(currentPose:Pose2?=null,nowMs:Long?=null):PlanJob? {
        if(state==NavState.LOCKED) { reason="锁停状态禁止规划"; return null }
        if(state==NavState.RUNNING || state==NavState.STARTING) { reason="运行中不能重新规划"; return null }
        val goal=target ?: run { reason="请先选择目标"; return null }
        val pose=currentPose ?: nowMs?.let { estimator.current(it) } ?: run { reason="定位不可用，不能规划：${localizationReason()}"; return null }
        cancelPlan(); path=emptyList(); tracker.reset()
        state=NavState.PLANNING; reason="正在规划路径…"
        return PlanJob(planner,pose,goal,targetYaw).also { activeJob=it }
    }
    /** Apply a finished job; stale jobs (cancelled, superseded, or the state moved on) are ignored. */
    fun finishPlan(job:PlanJob,result:PathPlan):Boolean {
        if(job!==activeJob || job.cancelled || state!=NavState.PLANNING) return false
        activeJob=null
        if(!result.success) { state=NavState.IDLE; reason=result.error ?: "无可行路径"; return false }
        path=result.points; state=NavState.READY; reason="路径已就绪（%.1f m），等待人工启动".format(result.length)
        return true
    }
    private fun cancelPlan() { activeJob?.cancelled=true; activeJob=null; if(state==NavState.PLANNING) state=NavState.IDLE }
    fun start(nowMs:Long):Boolean {
        if(state!=NavState.READY && state!=NavState.PAUSED) { reason="必须先规划有效路径再启动"; return false }
        if(faults.isNotEmpty()) { lock(faultText()); return false }
        if(estimator.current(nowMs)==null) { reason="定位不可用：${localizationReason()}"; return false }
        if(!link.statusFresh(nowMs)) { reason="下位机状态不可用，不能启动"; return false }
        state=NavState.STARTING; startedAt=nowMs; reason="正在向下位机申请启动"
        return true
    }
    /** Hold-to-drive mode (disabled unless configured): the same start handshake, no path. */
    fun startManual(nowMs:Long):Boolean {
        if(!config.manualEnabled) { reason="手动遥控未开启（需在直线验收后于配置中开启）"; return false }
        if(state==NavState.LOCKED || state==NavState.RUNNING || state==NavState.STARTING) { reason="当前状态不能进入手动遥控"; return false }
        if(estimator.current(nowMs)==null) { reason="定位不可用：${localizationReason()}"; return false }
        if(!link.statusFresh(nowMs)) { reason="下位机状态不可用，不能启动"; return false }
        path=emptyList(); tracker.reset(); manual=true; manualCommand=MotionCommand.STOP
        state=NavState.STARTING; startedAt=nowMs; reason="正在向下位机申请手动遥控"
        return true
    }
    /** Escort mode (off unless configured): same start handshake as navigation; needs the badge in view. */
    fun startFollow(nowMs:Long):Boolean {
        if(!config.follow.enabled) { reason="跟随功能未开启（需在配置中开启）"; return false }
        if(state==NavState.LOCKED || state==NavState.RUNNING || state==NavState.STARTING) { reason="当前状态不能进入跟随"; return false }
        if(estimator.current(nowMs)==null) { reason="定位不可用：${localizationReason()}"; return false }
        if(!link.statusFresh(nowMs)) { reason="下位机状态不可用，不能启动"; return false }
        val t=followTarget
        if(t==null || nowMs-t.capturedMs>config.follow.lostHoldMs) { reason="未看到跟随胸牌（编号 ${config.follow.tagId}）"; return false }
        cancelPlan(); path=emptyList(); tracker.reset(); manual=false; follow=true
        state=NavState.STARTING; startedAt=nowMs; reason="正在向下位机申请跟随"
        return true
    }
    /**
     * Holonomic drive request (mecanum): forward/reverse, sideways and rotation in any mix. One factor scales all
     * three to the envelope limit, so the direction is kept. It expires after manualInputTtlMs (release = stop).
     */
    fun manualInput(linear:Double,angular:Double,nowMs:Long,lateral:Double=0.0):Boolean {
        if(!manual || state!=NavState.RUNNING) { reason="不在手动遥控状态"; return false }
        if(!linear.isFinite() || !angular.isFinite() || !lateral.isFinite()) { lock("手动指令无效"); return false }
        val r=config.robot
        val e=r.envelopeSpeed(linear,angular,lateral)
        val scale=if(e>r.maxEnvelopeSpeedMps) r.maxEnvelopeSpeedMps/e else 1.0
        manualCommand=MotionCommand(linear*scale,angular*scale,lateral*scale); manualAt=nowMs; return true
    }
    fun pause() {
        if(state==NavState.RUNNING || state==NavState.STARTING) {
            command=MotionCommand.STOP; link.sendStop(); tracker.reset()
            if(manual) { manual=false; state=if(path.isEmpty()) NavState.IDLE else NavState.PAUSED; reason="已退出手动遥控"; return }
            if(follow) { follow=false; state=NavState.IDLE; reason="已退出跟随"; return }
            state=NavState.PAUSED; reason="已暂停；需人工再次启动"
        }
    }
    fun stop(message:String="操作者软件锁停，不是实体急停")=lock(message)
    fun clearFaults():Boolean {
        if(state!=NavState.LOCKED) { reason="当前没有锁定"; return false }
        if(faults.isNotEmpty()) { reason="仍有未解除的原因：${faultText()}"; return false }
        cancelPlan(); target=null; targetYaw=null; path=emptyList(); tracker.reset()
        state=NavState.IDLE; reason="已人工清锁，仍未启动；请重新选择目标并规划"; return true
    }
    fun injectFault(type:String) { if(type in FAULTS) { faults.add(type); lock(FAULTS.getValue(type)) } else lock("未知故障类型，保守锁停") }
    fun resolveFault(type:String) { faults.remove(type); if(state==NavState.LOCKED) reason=if(faults.isEmpty()) "原因已解除；仍锁定，请人工清锁" else "仍有故障：${faultText()}" }
    /** Operator-drawn obstacle (e.g. an unknown obstacle seen by the lidar). Never starts motion; the caller may re-plan. */
    fun addObstacle(polygon:List<Vec2>):Boolean {
        val next=try { map.copy(obstacles=map.obstacles+listOf(polygon)) } catch(e:IllegalArgumentException) { reason="障碍无效：${e.message}"; return false }
        updateMap(next)
        if(state==NavState.RUNNING || state==NavState.STARTING) lock("地图已更新，停车后重新规划")
        else if("obstacle" in faults && blocking.isNotEmpty() &&
            blocking.all { p -> inside(p,polygon) || edges(polygon).any { (a,b) -> pointSegmentDistance(p,a,b)<=OBSTACLE_COVER_M } }) {
            // The operator has mapped what stopped the car: the planner now knows it.
            faults.remove("obstacle"); blocking=emptyList()
            reason=if(faults.isEmpty()) "障碍已画入地图；仍锁定，请人工清锁" else "仍有故障：${faultText()}"
        }
        return true
    }
    /**
     * Operator confirms a transient obstacle (for example a person) has gone. Accepted only when live sensors
     * agree right now: fresh lidar with nothing within the stop distance and all ultrasonic channels valid
     * and clear. It only removes the fault; the car stays locked until an explicit clear and start.
     */
    fun confirmObstacleGone(nowMs:Long):Boolean {
        if(state!=NavState.LOCKED || "obstacle" !in faults) { reason="当前没有未知障碍故障"; return false }
        val status=link.lastStatus
        if(status==null || !link.statusFresh(nowMs)) { reason="下位机状态不可用，无法复核障碍"; return false }
        val lidar=lastLidar
        val age=lidar?.let { nowMs-it.capturedMs }
        if(lidar==null || age==null || age<0 || age>=config.thresholds.lidarFreshnessMs) { reason="雷达数据缺失或过期，无法复核障碍"; return false }
        val near=lidar.bodyPoints.minOfOrNull { config.robot.bodyDistance(it) } ?: Double.POSITIVE_INFINITY
        val sonar=if(status.allRangesValid) status.rangesMm.minOrNull()!!/1000.0 else 0.0
        val closest=min(near,sonar)
        if(closest<=config.thresholds.stopM) { reason="传感器仍检测到障碍（最近 %.2f m），不能确认".format(closest); return false }
        faults.remove("obstacle"); blocking=emptyList()
        reason=if(faults.isEmpty()) "已确认障碍离开；仍锁定，请人工清锁" else "仍有故障：${faultText()}"
        return true
    }
    /** Undo the most recent operator-drawn obstacle; the surveyed base map is never edited here. */
    fun removeLastOperatorObstacle():Boolean {
        if(map.obstacles.size<=baseObstacleCount) { reason="没有可撤销的操作者障碍"; return false }
        updateMap(map.copy(obstacles=map.obstacles.dropLast(1)))
        if(state==NavState.RUNNING || state==NavState.STARTING) lock("地图已更新，停车后重新规划")
        return true
    }
    fun updateMap(next:MapData) {
        cancelPlan()
        map=next; mapRevision++
        solver=TagPoseSolver(next,cameraMounts)
        checker=FootprintChecker(next,config.planningRobot)
        planner=plannerFor(next,checker)
        runtimeChecker=FootprintChecker(next,config.robot,checker.field)
        path=emptyList(); tracker.reset()
        if(state==NavState.READY || state==NavState.ARRIVED || state==NavState.PAUSED) state=NavState.IDLE
    }

    // ---------- control tick ----------
    fun tick(nowMs:Long) {
        val previous=lastTick
        if(previous!=null && nowMs<previous) { lock("控制时钟异常"); lastTick=nowMs; return }
        val active=state==NavState.RUNNING || state==NavState.STARTING
        if(previous!=null && active && nowMs-previous>config.stallMs) { lock("导航循环卡顿，已锁停"); lastTick=nowMs; return }
        val dt=if(previous==null) 0.0 else (nowMs-previous)/1000.0
        lastTick=nowMs
        if(link.sessionEpoch!=epoch) {
            val first=epoch==0 && link.session!=null && state==NavState.LOCKED
            epoch=link.sessionEpoch
            if(!first) lock("下位机会话变化（重启或重连），保持锁定")
        }
        val status=link.lastStatus
        val fresh=link.statusFresh(nowMs)
        if(active && !fresh) { lock("下位机状态超时"); return }
        val pose=estimator.current(nowMs)
        when(state) {
            NavState.STARTING -> stepStart(nowMs,status)
            NavState.RUNNING -> stepRunning(nowMs,dt,status,pose)
            else -> if(fresh) { command=MotionCommand.STOP; link.sendVelocity(command) }
        }
    }

    /** Null when the attitude allows running; otherwise the lock message. */
    private fun tiltProblem(s:StatusFrame):String? = when {
        config.tilt.imuRequired && !s.imuValid -> "姿态传感器无效或过期"
        s.imuValid && s.tiltRad>=config.tilt.lockRad -> "车体倾斜 %.1f°（俯仰 %.1f°，横滚 %.1f°），已锁停".format(
            s.tiltRad*180/Math.PI,s.pitchMrad*0.18/Math.PI,s.rollMrad*0.18/Math.PI)
        else -> null
    }
    private fun stepStart(nowMs:Long,status:StatusFrame?) {
        if(status==null) return
        tiltProblem(status)?.let { lock("启动失败：$it"); return }
        if(nowMs-startedAt>config.startTimeoutMs) { lock(startFailure(status)); return }
        command=MotionCommand.STOP
        link.sendVelocity(command) // the MCU requires fresh all-zero commands before arming and starting
        when(status.state) {
            StatusFrame.STATE_LOCKED -> link.sendClear()
            StatusFrame.STATE_IDLE -> link.sendArm()
            StatusFrame.STATE_ARMED -> link.sendStart()
            StatusFrame.STATE_RUNNING -> {
                val inputs=safetyInputs(status,true)
                gate.clearFault(nowMs,inputs); gate.arm(nowMs,inputs)
                if(!gate.physicalStart(nowMs,inputs)) { lock("平板安全门控拒绝启动：${gate.reason}"); return }
                tracker.reset(); estimator.slip.reset(); state=NavState.RUNNING; reason="运行中"
            }
        }
    }

    private fun stepRunning(nowMs:Long,dt:Double,status:StatusFrame?,pose:Pose2?) {
        if(status==null || !status.running) { lock("下位机已锁定：${mcuReason(status)}"); return }
        if(pose==null) { faults.add("localization"); lock("定位失效：${localizationReason()}"); return }
        tiltProblem(status)?.let { lock(it); return }
        if(estimator.slip.stuck) { lock("车轮空转：轮子在转但车体几乎没动（可能陷在草地/沙地或被卡住）"); return }
        val ranges=status.rangesMm.mapIndexed { i,mm -> RangeReading(i,mm/1000.0,status.rangeValid(i),nowMs-link.lastStatusMs) }
        val lidar=lastLidar
        val clearance=policy.evaluate(command.linearMps,command.angularRadps,ranges,lidar,nowMs,command.lateralMps).let {
            // On a slope: creep, so a top-heavy body does not rock.
            if(status.tiltRad>=config.tilt.slowRad) it.copy(speedCapMps=minOf(it.speedCapMps,config.tilt.slowSpeedMps)) else it
        }
        lastClearance=clearance.minClearanceM
        if(clearance.stop) {
            blocking=lidar?.bodyPoints?.filter { config.robot.bodyDistance(it)<=config.thresholds.stopM }?.map { pose.transform(it) } ?: emptyList()
            if(blocking.isNotEmpty()) faults.add("obstacle")
            lock(clearance.reason ?: "净距不足"); return
        }
        // Unknown obstacles: stop while they are still well ahead, so there is room to plan around them.
        if(follow) {
            val t=followTarget
            if(t==null || nowMs-t.capturedMs>config.follow.giveUpMs) {
                pause(); reason="跟随胸牌丢失超过 ${config.follow.giveUpMs/1000} 秒，已退出跟随并停车"; return
            }
        }
        val intruders=if(manual || follow) emptyList() else pathIntruders(pose,lidar)
        if(intruders.isNotEmpty()) { blocking=intruders; faults.add("obstacle"); lock("前方路径上发现未知障碍，已提前停车"); return }
        val out=if(manual) {
            val fresh=nowMs-manualAt in 0..config.manualInputTtlMs
            val c=if(fresh) manualCommand else MotionCommand.STOP
            val cap=clearance.speedCapMps; val planar=hypot(c.linearMps,c.lateralMps)
            TrackOutput(if(planar>cap) MotionCommand(c.linearMps*cap/planar,c.angularRadps*cap/planar,c.lateralMps*cap/planar) else c)
        } else if(follow) {
            val t=followTarget!!
            if(nowMs-t.capturedMs>config.follow.lostHoldMs) { reason="跟随胸牌暂时看不到，原地等待"; TrackOutput(MotionCommand.STOP) }
            else {
                val (c,hold)=followController.command(pose,t.world,clearance.speedCapMps) { followClear(pose,it,lidar) }
                reason=hold ?: "跟随中"; TrackOutput(c)
            }
        } else tracker.update(pose,path,max(dt,0.001),clearance.speedCapMps,targetYaw)
        if(out.fault!=null) { lock(out.fault); return }
        if(out.arrived) {
            command=MotionCommand.STOP; link.sendVelocity(command); link.sendStop()
            state=NavState.ARRIVED; reason="已到达目标并停止"; path=emptyList(); return
        }
        if(!rolloutClear(pose,out.command,lidar)) { lock("前方路径受阻（前向推演）"); return }
        val filtered=gate.filter(out.command,nowMs,nowMs,safetyInputs(status,true,clearance.minClearanceM))
        if(gate.state==SafetyState.LOCKED) { lock("平板安全门控锁停：${gate.reason}"); return }
        command=filtered
        if(!link.sendVelocity(command)) lock("下位机链路写入失败：${link.lastError}")
    }

    /** Follow candidates must keep a little more than the stop distance from map and lidar over the rollout. */
    private fun followClear(pose:Pose2,cmd:MotionCommand,lidar:LidarScan?):Boolean {
        val keep=config.thresholds.stopM+0.05
        val world=lidar?.bodyPoints?.map { pose.transform(it) } ?: emptyList()
        var p=pose; var t=0.0
        while(t<config.rolloutS-1e-9) {
            p=integrateTwist(p,cmd,0.1); t+=0.1
            if(!runtimeChecker.free(p,keep) || runtimeChecker.pointClearance(p,world)<=keep) return false
        }
        return true
    }

    /** Lidar points (world frame) that would come within the stop distance of the footprint along the path ahead. */
    private fun pathIntruders(pose:Pose2,lidar:LidarScan?):List<Vec2> {
        if(lidar==null || path.size<2 || config.pathLookaheadM<=0) return emptyList()
        val world=lidar.bodyPoints.map { pose.transform(it) }
        if(world.isEmpty()) return emptyList()
        val nearest=path.indices.minByOrNull { path[it].pose.position.distance(pose.position) } ?: return emptyList()
        val s0=path[nearest].s; val hits=LinkedHashSet<Vec2>()
        var i=nearest
        while(i<path.size && path[i].s-s0<=config.pathLookaheadM) {
            val sample=path[i].pose
            world.filterTo(hits) { config.robot.bodyDistance(sample.toBody(it))<=config.thresholds.stopM }
            i+=4
        }
        return hits.toList()
    }

    /** Constant-command rollout over the horizon: map footprint (stop distance) and live lidar points. */
    private fun rolloutClear(pose:Pose2,cmd:MotionCommand,lidar:LidarScan?):Boolean {
        if(cmd==MotionCommand.STOP || config.rolloutS<=0) return true
        val world=lidar?.bodyPoints?.map { pose.transform(it) } ?: emptyList()
        var p=pose; var t=0.0
        while(t<config.rolloutS-1e-9) {
            val step=0.1
            p=integrateTwist(p,cmd,step)
            t+=step
            if(!runtimeChecker.free(p,config.thresholds.criticalM)) return false
            if(runtimeChecker.pointClearance(p,world)<=config.thresholds.criticalM) return false
        }
        return true
    }

    private fun safetyInputs(s:StatusFrame,localization:Boolean,clearance:Double=Double.POSITIVE_INFINITY)=SafetyInputs(
        hardwareReady=s.flag(StatusFrame.FLAG_HAL_READY) && !s.flag(StatusFrame.FLAG_DRIVE_FAULT),
        localizationTrusted=localization,distancesValid=s.allRangesValid,
        minClearanceM=minOf(clearance,s.rangesMm.min()/1000.0),
        emergencyStop=!s.flag(StatusFrame.FLAG_ESTOP_RELEASED) || s.bumperMask!=0,
        stopDistanceM=config.thresholds.stopM)

    private fun startFailure(s:StatusFrame):String = when {
        !s.flag(StatusFrame.FLAG_REMOTE_START_KEY) -> "启动失败：车上“允许遥控启动”钥匙未打开"
        !s.flag(StatusFrame.FLAG_ESTOP_RX_ONLINE) -> "启动失败：无线急停接收器不在线"
        !s.flag(StatusFrame.FLAG_ESTOP_RELEASED) -> "启动失败：急停未释放"
        !s.flag(StatusFrame.FLAG_HAL_READY) -> "启动失败：下位机硬件未就绪"
        else -> "启动失败：下位机未进入运行（状态 ${s.state}，故障位 ${s.faults}）"
    }
    private fun mcuReason(s:StatusFrame?):String = if(s==null) "无状态" else if(s.faults!=0) mcuFaultText(s.faults) else "状态 ${s.state}"

    private fun lock(message:String) {
        cancelPlan()
        command=MotionCommand.STOP; manual=false; follow=false; manualCommand=MotionCommand.STOP
        if(link.session!=null) { link.sendVelocity(MotionCommand.STOP); link.sendStop() }
        tracker.reset(); path=emptyList()
        state=NavState.LOCKED; reason=message.take(300)
    }
    private fun faultText()=faults.joinToString("；") { FAULTS[it] ?: it }

    fun snapshot(nowMs:Long):NavSnapshot {
        val s=link.lastStatus
        return NavSnapshot(state,reason,estimator.current(nowMs),target,targetYaw,
            path.filterIndexed { i,_ -> i%4==0 || i==path.lastIndex }.map { it.pose },command,faults.toList(),mapRevision,
            lastClearance,link.statusFresh(nowMs),s?.state,s?.flags,blocking,if(estimator.current(nowMs)==null) localizationReason() else null,manual,follow,
            followTarget?.takeIf { nowMs-it.capturedMs<=config.follow.giveUpMs }?.world,estimator.slip.ratio)
    }
}
