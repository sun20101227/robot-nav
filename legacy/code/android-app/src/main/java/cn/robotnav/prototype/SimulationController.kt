package cn.robotnav.prototype

import android.os.SystemClock
import cn.robotnav.core.AStarPlanner
import cn.robotnav.core.GridMap
import cn.robotnav.core.MapCodec
import cn.robotnav.core.MapData
import cn.robotnav.core.PathFollower
import cn.robotnav.core.Pose2
import cn.robotnav.core.Vec2
import cn.robotnav.core.wrapAngle
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin

/** Main-thread-only, in-memory simulation. There is deliberately no hardware output interface. */
internal class SimulationController {
    enum class State {
        NO_MAP, IDLE, READY, RUNNING, PAUSED, FAULT_LOCKED
    }

    var state = State.NO_MAP
        private set
    var map: MapData? = null
        private set
    var pose = Pose2(1.0, 1.0, 0.0)
        private set
    var target: Vec2? = null
        private set
    var path: List<Vec2> = emptyList()
        private set
    var actualSimulatedSpeedMps = 0.0
        private set
    var actualSimulatedYawRateRadps = 0.0
        private set
    var localizationValid = true
        private set
    var unknownObstaclePresent = false
        private set
    var pauseLatched = true
        private set
    var fault: String? = null
        private set
    var message = "地图尚未加载；禁止运行"
        private set
    var isForeground = false
        private set

    private var grid: GridMap? = null
    private var follower: PathFollower? = null
    private var lastTickMs: Long? = null
    private var previousLinearMps = 0.0

    val canRun: Boolean
        get() = isForeground && grid != null && fault == null && localizationValid &&
            !unknownObstaclePresent && path.isNotEmpty() &&
            (state == State.READY || state == State.PAUSED)
    val canPlan: Boolean
        get() = isForeground && grid != null && fault == null && target != null &&
            state != State.RUNNING
    val canSelectTarget: Boolean
        get() = isForeground && grid != null && fault == null
    val canReset: Boolean
        get() = isForeground && grid != null && state == State.FAULT_LOCKED

    fun loadMap(readText: () -> String) {
        stopMotion()
        map = null
        grid = null
        follower = null
        path = emptyList()
        target = null
        pose = Pose2(1.0, 1.0, 0.0)
        localizationValid = true
        unknownObstaclePresent = false
        try {
            val decoded = MapCodec.decode(readText())
            validateSimulationMap(decoded)
            val loadedGrid = GridMap(decoded)
            require(loadedGrid.isPointFree(pose.position)) { "初始位姿不满足膨胀地图安全间隙" }
            map = decoded
            grid = loadedGrid
            follower = PathFollower(decoded.vehicle)
            fault = null
            state = State.IDLE
            message = "点击地图选择目标，再规划、开始；仅离线仿真"
        } catch (error: Exception) {
            // Fail closed. No silently substituted demo map, planner or motion output.
            map = null
            grid = null
            follower = null
            fault = "地图加载失败：${error.message ?: error.javaClass.simpleName}"
            state = State.NO_MAP
            message = "禁止运行；修复 config/demo-map.json 后重新启动应用"
        }
    }

    private fun validateSimulationMap(data: MapData) {
        require(data.simulationOnly) { "拒绝加载非 simulationOnly 地图" }
        require(data.resolutionM.isFinite() && data.resolutionM > 0.0) { "地图分辨率无效" }
        require(data.boundary.size >= 3) { "地图边界无效" }
        require(data.boundary.all { it.x.isFinite() && it.y.isFinite() }) { "地图边界包含非有限坐标" }
        val spanX = data.boundary.maxOf { it.x } - data.boundary.minOf { it.x }
        val spanY = data.boundary.maxOf { it.y } - data.boundary.minOf { it.y }
        require(spanX.isFinite() && spanX > 0.0 && spanY.isFinite() && spanY > 0.0) { "地图范围无效" }
        require(data.obstacles.all { polygon ->
            polygon.size >= 3 && polygon.all { it.x.isFinite() && it.y.isFinite() }
        }) { "障碍物多边形无效" }
        val vehicle = data.vehicle
        require(vehicle.radiusM.isFinite() && vehicle.radiusM > 0.0 &&
            vehicle.safetyMarginM.isFinite() && vehicle.safetyMarginM >= 0.0 &&
            vehicle.maxSpeedMps.isFinite() && vehicle.maxSpeedMps > 0.0 &&
            vehicle.maxYawRateRadps.isFinite() && vehicle.maxYawRateRadps > 0.0 &&
            vehicle.maxAccelMps2.isFinite() && vehicle.maxAccelMps2 > 0.0) { "车辆参数无效" }
        require(vehicle.maxSpeedMps <= 0.10 && vehicle.maxAccelMps2 <= 0.10) { "超出低速仿真基线" }
    }

    fun foreground() {
        isForeground = true
        // onResume is not permission to run. Only the explicit Start action releases the latch.
        stopMotion()
        if (state == State.RUNNING) state = State.PAUSED
        if (grid != null && fault == null) message = if (path.isEmpty()) {
            "已进入前台，保持停止；请选择目标、规划后显式开始"
        } else {
            "已进入前台，保持暂停；请显式点击开始"
        }
    }

    fun background() {
        isForeground = false
        stopMotion()
        if (grid != null && state != State.FAULT_LOCKED) {
            state = State.PAUSED
            message = "应用进入后台：仿真循环已停止并锁存暂停；返回不会自动开始"
        }
    }

    fun selectTarget(point: Vec2) {
        if (!canSelectTarget) return
        stopMotion()
        state = State.IDLE
        path = emptyList()
        val currentGrid = grid ?: return
        if (!point.x.isFinite() || !point.y.isFinite() || !currentGrid.isPointFree(point)) {
            target = null
            message = "目标无效：须位于边界内且远离膨胀障碍；保持停止"
            return
        }
        target = point
        message = "已选择目标；旧路径已清除，请重新规划"
    }

    fun plan() {
        if (!canPlan) return
        stopMotion()
        val currentGrid = grid ?: return
        val goal = target ?: return
        path = emptyList()
        state = State.IDLE
        try {
            val result = AStarPlanner(currentGrid).plan(pose.position, goal)
            if (!result.success || result.path.isEmpty()) {
                message = "规划失败：${result.error ?: "无可用路径"}；保持停止"
                return
            }
            val validPath = result.path.all { it.x.isFinite() && it.y.isFinite() && currentGrid.isPointFree(it) } &&
                currentGrid.isSegmentFree(pose.position, result.path.first()) &&
                result.path.zipWithNext().all { (a, b) -> currentGrid.isSegmentFree(a, b) } &&
                distance(result.path.last(), goal) <= GOAL_TOLERANCE_M
            if (!validPath) {
                lockFault("规划器返回不可安全执行的路径；必须 RESET 后重新规划")
                return
            }
            path = result.path.toList()
            follower?.reset()
            state = State.READY
            message = "规划完成（${path.size} 个路径点）；保持停止，点击开始才运行"
        } catch (error: Exception) {
            lockFault("规划异常：${error.message ?: error.javaClass.simpleName}")
        }
    }

    fun start(): Boolean {
        if (!canRun) return false
        val goal = target ?: return false
        if (distance(pose.position, goal) <= GOAL_TOLERANCE_M) {
            pause("已在目标 0.08 m 范围内；保持暂停")
            return false
        }
        // Retain the follower's waypoint across pause/resume; a new plan resets it.
        previousLinearMps = 0.0
        actualSimulatedSpeedMps = 0.0
        actualSimulatedYawRateRadps = 0.0
        pauseLatched = false
        lastTickMs = SystemClock.elapsedRealtime()
        state = State.RUNNING
        message = "SIMULATION 正在运行；无 USB、电机、相机或真实定位输出"
        return true
    }

    fun pause(reason: String = "用户暂停；必须再次显式点击开始") {
        stopMotion()
        if (grid != null && state != State.FAULT_LOCKED) {
            state = State.PAUSED
            message = reason
        }
    }

    fun injectLocalizationLoss() {
        if (grid == null || !isForeground) return
        localizationValid = false
        lockFault("模拟定位失效：STOP LOCK；须显式 RESET，再规划、开始")
    }

    fun injectUnknownObstacle() {
        if (grid == null || !isForeground) return
        unknownObstaclePresent = true
        lockFault("模拟未知障碍已确认：STOP LOCK；禁止自动恢复，须显式 RESET")
    }

    fun restoreFaultLatch(reason: String, localizationLost: Boolean, unknownObstacle: Boolean) {
        if (grid == null) return // An invalid map is already fail-closed.
        localizationValid = !localizationLost
        unknownObstaclePresent = unknownObstacle
        lockFault(reason)
        message = "已恢复模拟故障闭锁；Activity / 进程重建不会清故障，须显式 RESET"
    }

    fun clearFaults() {
        if (!canReset) return
        // RESET explicitly clears the injected condition; it is not a claim about real sensors.
        stopMotion()
        localizationValid = true
        unknownObstaclePresent = false
        fault = null
        path = emptyList()
        state = State.IDLE
        follower?.reset()
        message = "RESET 已清除模拟故障；仍停止，旧路径作废。须重新规划后显式开始"
    }

    /** Returns true only while another UI tick should be scheduled. */
    fun tick(): Boolean {
        if (!isForeground || pauseLatched || state != State.RUNNING) return false
        val now = SystemClock.elapsedRealtime()
        val previousTick = lastTickMs ?: run {
            lockFault("仿真时钟无效；须 RESET")
            return false
        }
        val elapsedMs = now - previousTick
        if (elapsedMs > STALE_LIMIT_MS || elapsedMs < 0L) {
            lockFault("UI 更新超时（${elapsedMs} ms）：STOP LOCK；不补算时间跳跃，须 RESET")
            return false
        }
        if (elapsedMs == 0L) return true
        lastTickMs = now
        val dt = elapsedMs / 1000.0
        val currentMap = map ?: return failMissingMap()
        val currentGrid = grid ?: return failMissingMap()
        val currentFollower = follower ?: return failMissingMap()
        val goal = target ?: return failMissingMap()
        if (!localizationValid || unknownObstaclePresent) {
            lockFault("模拟安全输入不满足；须 RESET")
            return false
        }
        if (distance(pose.position, goal) <= GOAL_TOLERANCE_M) {
            pause("到达目标（距离 ≤ 0.08 m）；已暂停，无自动下一段")
            return false
        }
        try {
            val command = currentFollower.update(pose, path, dt)
            if (!command.linearMps.isFinite() || !command.angularRadps.isFinite()) {
                lockFault("跟踪器返回非有限速度；须 RESET")
                return false
            }
            val vehicle = currentMap.vehicle
            val desiredLinear = command.linearMps.coerceIn(0.0, vehicle.maxSpeedMps)
            val accelerationStep = vehicle.maxAccelMps2 * dt
            // Accept requested slowdown immediately: carrying old speed into a turn would
            // contradict the core follower's stop-before-turn policy. Physical braking is pending.
            val linear = min(desiredLinear, previousLinearMps + accelerationStep)
            val angular = command.angularRadps.coerceIn(-vehicle.maxYawRateRadps, vehicle.maxYawRateRadps)
            // Forward-only Euler integration; zero-linear yaw turns are allowed ONLY in simulation.
            // No wall-clock catch-up, teleport-to-path or command is sent to any device.
            val nextPose = Pose2(
                pose.x + linear * cos(pose.yaw) * dt,
                pose.y + linear * sin(pose.yaw) * dt,
                wrapAngle(pose.yaw + angular * dt)
            )
            if (!nextPose.x.isFinite() || !nextPose.y.isFinite() || !nextPose.yaw.isFinite() ||
                !currentGrid.isPointFree(nextPose.position) ||
                !currentGrid.isSegmentFree(pose.position, nextPose.position)) {
                lockFault("预测步不满足膨胀地图安全间隙：STOP LOCK；未应用该步，须 RESET")
                return false
            }
            val previousPose = pose
            pose = nextPose
            // Measured from the accepted simulated pose delta, not the requested command.
            actualSimulatedSpeedMps = distance(previousPose.position, nextPose.position) / dt
            actualSimulatedYawRateRadps = wrapAngle(nextPose.yaw - previousPose.yaw) / dt
            previousLinearMps = linear
            if (distance(pose.position, goal) <= GOAL_TOLERANCE_M) {
                pause("到达目标（距离 ≤ 0.08 m）；已暂停，无自动下一段")
                return false
            }
            return true
        } catch (error: Exception) {
            lockFault("仿真运行异常：${error.message ?: error.javaClass.simpleName}")
            return false
        }
    }

    private fun failMissingMap(): Boolean {
        lockFault("仿真运行数据缺失；禁止运行")
        return false
    }

    private fun lockFault(reason: String) {
        stopMotion()
        path = emptyList()
        state = State.FAULT_LOCKED
        follower?.reset()
        fault = reason
        message = "故障闭锁：先清故障 / RESET，再规划、开始；从不自动恢复"
    }

    private fun stopMotion() {
        actualSimulatedSpeedMps = 0.0
        actualSimulatedYawRateRadps = 0.0
        previousLinearMps = 0.0
        lastTickMs = null
        pauseLatched = true
    }

    private fun distance(a: Vec2, b: Vec2): Double = hypot(a.x - b.x, a.y - b.y)

    companion object {
        const val TICK_INTERVAL_MS = 33L
        private const val STALE_LIMIT_MS = 200L
        private const val GOAL_TOLERANCE_M = 0.08
    }
}
