package cn.robotnav.prototype

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.InputDevice
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import cn.robotnav.core.Vec2
import java.util.Locale
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin

/** Canvas view of the software model; no image stream, camera preview or sensor data. */
internal class SimulationMapView(
    context: Context,
    private val simulation: SimulationController,
    private val onTargetSelected: (Vec2) -> Unit
) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val worldRect = RectF()
    private var minX = 0.0
    private var minY = 0.0
    private var maxY = 0.0
    private var pixelsPerM = 1f
    private var transformValid = false
    private var downX = 0f
    private var downY = 0f
    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop

    init {
        setBackgroundColor(Color.rgb(240, 245, 249))
        isClickable = true
        isFocusable = true
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
        contentDescription = "仅仿真地图。鼠标左键点击或触摸选择目标；不是相机或真实导航。"
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        transformValid = false
        val map = simulation.map
        if (map == null) {
            label(canvas, "SIMULATION · 地图不可用", dp(18f), height / 2f, 18f, DANGER)
            label(canvas, "加载失败时禁止运行，无回退地图", dp(18f), height / 2f + dp(26f), 12f, INK)
            return
        }
        minX = map.boundary.minOf { it.x }
        minY = map.boundary.minOf { it.y }
        val maxX = map.boundary.maxOf { it.x }
        maxY = map.boundary.maxOf { it.y }
        val spanX = maxX - minX
        val spanY = maxY - minY
        val margin = dp(30f)
        val availableWidth = width - 2 * margin
        val availableHeight = height - 2 * margin
        if (spanX <= 0 || spanY <= 0 || availableWidth <= 0 || availableHeight <= 0) return
        pixelsPerM = min(availableWidth / spanX, availableHeight / spanY).toFloat()
        val drawnWidth = (spanX * pixelsPerM).toFloat()
        val drawnHeight = (spanY * pixelsPerM).toFloat()
        worldRect.set(
            (width - drawnWidth) / 2f,
            (height - drawnHeight) / 2f,
            (width + drawnWidth) / 2f,
            (height + drawnHeight) / 2f
        )
        transformValid = true
        val boundaryPath = polygonPath(map.boundary)
        paint.style = Paint.Style.FILL
        paint.color = Color.WHITE
        canvas.drawPath(boundaryPath, paint)

        canvas.save()
        canvas.clipPath(boundaryPath)
        paint.style = Paint.Style.STROKE
        paint.color = Color.rgb(225, 233, 239)
        paint.strokeWidth = dp(1f)
        // Bounded line count also keeps malformed/very large maps from blocking the UI.
        val gridStep = maxOf(0.5, maxOf(spanX, spanY) / 100.0)
        for (index in 0..100) {
            val x = minX + index * gridStep
            if (x > maxX) break
            canvas.drawLine(screenX(x), worldRect.top, screenX(x), worldRect.bottom, paint)
        }
        for (index in 0..100) {
            val y = minY + index * gridStep
            if (y > maxY) break
            canvas.drawLine(worldRect.left, screenY(y), worldRect.right, screenY(y), paint)
        }
        paint.style = Paint.Style.FILL
        paint.color = Color.rgb(65, 80, 98)
        map.obstacles.forEach { canvas.drawPath(polygonPath(it), paint) }

        val route = simulation.path
        if (route.isNotEmpty()) {
            val drawnPath = Path()
            drawnPath.moveTo(screenX(route.first().x), screenY(route.first().y))
            route.drop(1).forEach { drawnPath.lineTo(screenX(it.x), screenY(it.y)) }
            paint.style = Paint.Style.STROKE
            paint.strokeWidth = dp(3f)
            paint.color = ROUTE
            canvas.drawPath(drawnPath, paint)
        }

        simulation.target?.let { target ->
            val tx = screenX(target.x)
            val ty = screenY(target.y)
            paint.style = Paint.Style.STROKE
            paint.color = TARGET
            paint.strokeWidth = dp(2f)
            canvas.drawCircle(tx, ty, dp(9f), paint)
            canvas.drawLine(tx - dp(14f), ty, tx + dp(14f), ty, paint)
            canvas.drawLine(tx, ty - dp(14f), tx, ty + dp(14f), paint)
            label(canvas, "TARGET", tx + dp(12f), ty - dp(12f), 10f, TARGET)
        }

        val pose = simulation.pose
        val px = screenX(pose.x)
        val py = screenY(pose.y)
        val radius = (map.vehicle.radiusM * pixelsPerM).toFloat()
        val paddedRadius = ((map.vehicle.radiusM + map.vehicle.safetyMarginM) * pixelsPerM).toFloat()
        paint.style = Paint.Style.FILL
        paint.color = Color.argb(35, 18, 136, 125)
        canvas.drawCircle(px, py, paddedRadius, paint)
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(1f)
        paint.color = VEHICLE
        canvas.drawCircle(px, py, paddedRadius, paint)
        paint.style = Paint.Style.FILL
        paint.color = if (simulation.localizationValid) VEHICLE else DANGER
        canvas.drawCircle(px, py, radius, paint)

        val headingLength = map.vehicle.radiusM + 0.23
        val hx = screenX(pose.x + headingLength * cos(pose.yaw))
        val hy = screenY(pose.y + headingLength * sin(pose.yaw))
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(3f)
        paint.color = Color.rgb(16, 42, 62)
        canvas.drawLine(px, py, hx, hy, paint)
        val wingLength = 0.15
        val wingAngle = 0.55
        canvas.drawLine(hx, hy,
            screenX(pose.x + headingLength * cos(pose.yaw) - wingLength * cos(pose.yaw - wingAngle)),
            screenY(pose.y + headingLength * sin(pose.yaw) - wingLength * sin(pose.yaw - wingAngle)), paint)
        canvas.drawLine(hx, hy,
            screenX(pose.x + headingLength * cos(pose.yaw) - wingLength * cos(pose.yaw + wingAngle)),
            screenY(pose.y + headingLength * sin(pose.yaw) - wingLength * sin(pose.yaw + wingAngle)), paint)
        canvas.restore()

        paint.style = Paint.Style.STROKE
        paint.strokeWidth = dp(2f)
        paint.color = INK
        canvas.drawPath(boundaryPath, paint)
        label(canvas, String.format(Locale.US, "%.1f m", spanX), worldRect.centerX() - dp(18f), worldRect.bottom + dp(19f), 11f, INK)
        label(canvas, String.format(Locale.US, "%.1f m", spanY), dp(2f), worldRect.centerY(), 10f, INK)
        label(canvas, "SIMULATION ONLY", worldRect.left + dp(8f), worldRect.top + dp(20f), 13f, DANGER)
        if (simulation.unknownObstaclePresent) {
            label(canvas, "未知障碍 → STOP LOCK", worldRect.left + dp(8f), worldRect.top + dp(41f), 12f, DANGER)
        } else if (!simulation.localizationValid) {
            label(canvas, "定位失效 → STOP LOCK", worldRect.left + dp(8f), worldRect.top + dp(41f), 12f, DANGER)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (event.isFromSource(InputDevice.SOURCE_MOUSE) &&
                    (event.buttonState and MotionEvent.BUTTON_PRIMARY) == 0) return false
                downX = event.x
                downY = event.y
                return true
            }
            MotionEvent.ACTION_UP -> {
                if (hypot((event.x - downX).toDouble(), (event.y - downY).toDouble()) <= touchSlop) {
                    performClick()
                    if (transformValid && worldRect.contains(event.x, event.y)) {
                        onTargetSelected(Vec2(
                            minX + (event.x - worldRect.left) / pixelsPerM,
                            maxY - (event.y - worldRect.top) / pixelsPerM
                        ))
                    }
                }
                return true
            }
            MotionEvent.ACTION_MOVE, MotionEvent.ACTION_CANCEL -> return true
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }

    private fun polygonPath(points: List<Vec2>): Path = Path().apply {
        if (points.isNotEmpty()) {
            moveTo(screenX(points.first().x), screenY(points.first().y))
            points.drop(1).forEach { lineTo(screenX(it.x), screenY(it.y)) }
            close()
        }
    }

    private fun screenX(x: Double): Float = worldRect.left + ((x - minX) * pixelsPerM).toFloat()
    private fun screenY(y: Double): Float = worldRect.top + ((maxY - y) * pixelsPerM).toFloat()
    private fun dp(value: Float): Float = value * resources.displayMetrics.density

    private fun label(canvas: Canvas, text: String, x: Float, y: Float, sizeSp: Float, color: Int) {
        paint.style = Paint.Style.FILL
        paint.color = color
        paint.textSize = sizeSp * resources.displayMetrics.scaledDensity
        canvas.drawText(text, x, y, paint)
    }

    companion object {
        private val INK = Color.rgb(30, 47, 65)
        private val VEHICLE = Color.rgb(18, 136, 125)
        private val ROUTE = Color.rgb(41, 111, 223)
        private val TARGET = Color.rgb(183, 84, 10)
        private val DANGER = Color.rgb(168, 32, 34)
    }
}
