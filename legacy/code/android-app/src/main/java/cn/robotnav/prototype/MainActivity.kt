package cn.robotnav.prototype

import android.app.Activity
import android.content.res.Configuration
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.util.Locale

/** Android 12+ framework Activity. No Compose, AppCompat, service, camera or USB stack. */
class MainActivity : Activity() {
    private val simulation = SimulationController()
    private val uiHandler = Handler(Looper.getMainLooper())
    private val faultPreferences by lazy { getSharedPreferences("simulation-fault-latch", MODE_PRIVATE) }
    private var persistedFaultSignature: String? = null
    private lateinit var mapView: SimulationMapView
    private lateinit var stateText: TextView
    private lateinit var telemetryText: TextView
    private lateinit var faultText: TextView
    private lateinit var detailText: TextView
    private lateinit var planButton: Button
    private lateinit var startButton: Button
    private lateinit var pauseButton: Button
    private lateinit var resetButton: Button
    private lateinit var localizationButton: Button
    private lateinit var obstacleButton: Button

    private val simulationTick = object : Runnable {
        override fun run() {
            val keepRunning = simulation.tick()
            render()
            if (keepRunning && simulation.isForeground) {
                uiHandler.postDelayed(this, SimulationController.TICK_INTERVAL_MS)
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Every Activity/process recreation starts stopped with a fresh simulated pose.
        // Saved state is intentionally never used to restore RUNNING or release a latch.
        simulation.loadMap {
            assets.open("demo-map.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
        }
        if (faultPreferences.getBoolean("locked", false)) {
            simulation.restoreFaultLatch(
                faultPreferences.getString("reason", null) ?: "上次模拟故障尚未 RESET",
                faultPreferences.getBoolean("localizationLost", false),
                faultPreferences.getBoolean("unknownObstacle", false)
            )
        }
        buildInterface()
        render()
    }

    override fun onResume() {
        super.onResume()
        stopTickLoop()
        simulation.foreground()
        render()
        // Do not post the simulation runnable here. Only the Start button may do so.
    }

    override fun onPause() {
        stopTickLoop()
        simulation.background()
        render()
        super.onPause()
    }

    override fun onStop() {
        stopTickLoop()
        simulation.background()
        super.onStop()
    }

    override fun onDestroy() {
        stopTickLoop()
        simulation.background()
        super.onDestroy()
    }

    private fun buildInterface() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(247, 249, 252))
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        root.addView(text("SIMULATION · 仅仿真", 24f).apply {
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.rgb(152, 25, 32))
            setPadding(dp(12), dp(8), dp(12), dp(8))
            gravity = Gravity.CENTER
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        root.addView(text("离线软件模型 · 无 USB 电机命令 · 无相机接入 · 非真实导航", 12f).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(5), 0, dp(5))
        })

        val landscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        val content = LinearLayout(this).apply {
            orientation = if (landscape) LinearLayout.HORIZONTAL else LinearLayout.VERTICAL
        }
        root.addView(content, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f
        ))
        mapView = SimulationMapView(this, simulation) { point ->
            if (simulation.canSelectTarget) {
                stopTickLoop()
                simulation.selectTarget(point)
                render()
            }
        }
        content.addView(mapView, if (landscape) {
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1.15f)
        } else {
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
        })
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(8), dp(4), dp(8), dp(4))
        }
        val scroll = ScrollView(this).apply { isFillViewport = true }
        scroll.addView(panel, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ))
        content.addView(scroll, if (landscape) {
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f)
        } else {
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1.15f)
        })
        panel.addView(button("离线网页设置 / 演示") {
            stopTickLoop()
            simulation.pause("打开网页演示；原生仿真保持暂停")
            render()
            startActivity(android.content.Intent(this, OfflineWebActivity::class.java))
        })
        panel.addView(text("鼠标左键 / 触摸选目标 → 规划 → 开始。运行中重新选点会立即暂停并清除旧路径。", 12f))
        stateText = text("", 17f).apply { setTypeface(typeface, android.graphics.Typeface.BOLD) }
        panel.addView(stateText)
        telemetryText = text("", 13f)
        panel.addView(telemetryText)
        faultText = text("", 13f).apply { setTextColor(Color.rgb(168, 32, 34)) }
        panel.addView(faultText)
        detailText = text("", 12f)
        panel.addView(detailText)

        planButton = button("规划") {
            stopTickLoop()
            simulation.plan()
            render()
        }
        startButton = button("开始") {
            stopTickLoop()
            if (simulation.start()) {
                uiHandler.postDelayed(simulationTick, SimulationController.TICK_INTERVAL_MS)
            }
            render()
        }
        pauseButton = button("暂停") {
            stopTickLoop()
            simulation.pause()
            render()
        }
        panel.addView(row(planButton, startButton, pauseButton))
        resetButton = button("清故障 / RESET（不启动）") {
            stopTickLoop()
            // Persisted fault state is removed ONLY by this explicit RESET action.
            if (faultPreferences.edit().clear().commit()) {
                persistedFaultSignature = null
                simulation.clearFaults()
            } else {
                simulation.restoreFaultLatch("RESET 无法写入本地故障锁存；保持停止", !simulation.localizationValid, simulation.unknownObstaclePresent)
            }
            render()
        }
        panel.addView(resetButton, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ))
        localizationButton = button("模拟定位失效") {
            stopTickLoop()
            simulation.injectLocalizationLoss()
            render()
        }
        obstacleButton = button("模拟未知障碍") {
            stopTickLoop()
            simulation.injectUnknownObstacle()
            render()
        }
        panel.addView(row(localizationButton, obstacleButton))
        panel.addView(text(
            "图例：深灰＝已知障碍；蓝线＝规划路径；橙色＝目标；绿色圆＝车辆；淡绿圈＝车辆半径＋安全余量；箭头＝模拟朝向。\n" +
                "未知障碍 / 定位失效 → STOP LOCK → 显式 RESET → 重新规划 → 显式开始。后台停止循环，返回不自启。",
            11f
        ))
        setContentView(root)
    }

    private fun render() {
        if (!::mapView.isInitialized) return
        persistFaultLatch()
        val stateLabel = when (simulation.state) {
            SimulationController.State.NO_MAP -> "NO MAP · 地图故障"
            SimulationController.State.IDLE -> "IDLE · 等待规划"
            SimulationController.State.READY -> "READY · 路径就绪，未启动"
            SimulationController.State.RUNNING -> "RUNNING · 仅仿真运行"
            SimulationController.State.PAUSED -> "PAUSED · 暂停"
            SimulationController.State.FAULT_LOCKED -> "STOP LOCK · 故障闭锁"
        }
        stateText.text = "$stateLabel  |  ${if (simulation.pauseLatched) "暂停锁存 ON" else "显式运行"}"
        stateText.setTextColor(if (simulation.fault == null) Color.rgb(21, 60, 81) else Color.rgb(168, 32, 34))
        val pose = simulation.pose
        val target = simulation.target
        val targetLabel = if (target == null) "未选择" else format("(%.2f, %.2f) m", target.x, target.y)
        telemetryText.text = "Map: ${simulation.map?.mapId ?: "不可用"}\n" +
            format("Vehicle (模拟): x %.2f m · y %.2f m · heading %.1f°\n", pose.x, pose.y, Math.toDegrees(pose.yaw)) +
            "Target: $targetLabel  |  Path: ${simulation.path.size} 点\n" +
            format("Actual simulated speed: %.3f m/s · yaw %.3f rad/s\n", simulation.actualSimulatedSpeedMps, simulation.actualSimulatedYawRateRadps) +
            "模拟定位：${if (simulation.localizationValid) "有效" else "失效"}  |  未知障碍：${if (simulation.unknownObstaclePresent) "已确认（注入）" else "未注入"}"
        faultText.text = simulation.fault?.let { "故障：$it" } ?: "无故障（仅描述模拟状态，不是硬件安全证明）"
        detailText.text = simulation.message
        planButton.isEnabled = simulation.canPlan
        startButton.isEnabled = simulation.canRun
        pauseButton.isEnabled = simulation.state == SimulationController.State.RUNNING
        resetButton.isEnabled = simulation.canReset
        localizationButton.isEnabled = simulation.map != null && simulation.isForeground && simulation.localizationValid
        obstacleButton.isEnabled = simulation.map != null && simulation.isForeground && !simulation.unknownObstaclePresent
        mapView.invalidate()
    }

    private fun persistFaultLatch() {
        if (simulation.state != SimulationController.State.FAULT_LOCKED) return
        val signature = "${simulation.fault}|${simulation.localizationValid}|${simulation.unknownObstaclePresent}"
        if (signature == persistedFaultSignature) return
        // Small synchronous write only after motion has stopped, never on a running tick.
        val saved = faultPreferences.edit()
            .putBoolean("locked", true)
            .putString("reason", simulation.fault)
            .putBoolean("localizationLost", !simulation.localizationValid)
            .putBoolean("unknownObstacle", simulation.unknownObstaclePresent)
            .commit()
        if (saved) {
            persistedFaultSignature = signature
        } else {
            simulation.restoreFaultLatch("模拟故障锁存无法写入存储；当前会话保持 STOP LOCK", !simulation.localizationValid, simulation.unknownObstaclePresent)
        }
    }

    private fun stopTickLoop() {
        uiHandler.removeCallbacksAndMessages(null)
    }

    private fun text(value: String, sizeSp: Float) = TextView(this).apply {
        text = value
        textSize = sizeSp
        setTextColor(Color.rgb(30, 47, 65))
        setPadding(0, dp(3), 0, dp(3))
    }

    private fun button(label: String, action: () -> Unit) = Button(this).apply {
        text = label
        textSize = 13f
        isAllCaps = false
        minHeight = dp(48)
        setOnClickListener { action() }
    }

    private fun row(vararg buttons: Button) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        buttons.forEach { button ->
            addView(button, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        }
    }

    private fun format(pattern: String, vararg values: Any): String = String.format(Locale.US, pattern, *values)
    private fun dp(value: Int): Int = (value * resources.displayMetrics.density + 0.5f).toInt()
}
