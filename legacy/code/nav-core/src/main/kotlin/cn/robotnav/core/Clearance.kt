package cn.robotnav.core

import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.min

/** Thresholds are footprint clearances (not raw sensor ranges); defaults mirror config.safety. */
data class ClearanceThresholds(val stopM:Double=0.5,val slowM:Double=0.8,val criticalM:Double=0.25,
    val slowSpeedMps:Double=0.08,val rangeFreshnessMs:Long=200,val lidarFreshnessMs:Long=300,val lidarRequired:Boolean=true) {
    init {
        require(criticalM>0 && stopM>criticalM && slowM>stopM && slowSpeedMps>0 && slowSpeedMps<=0.10)
        require(rangeFreshnessMs in 20..1000 && lidarFreshnessMs in 20..2000)
    }
}

/** One ultrasonic channel as reported by the MCU: already a footprint clearance in metres. */
data class RangeReading(val index:Int,val clearanceM:Double,val valid:Boolean,val ageMs:Long)

/** Lidar points already transformed into the vehicle body frame (x forward, y left), stamped on the control clock. */
data class LidarScan(val bodyPoints:List<Vec2>,val capturedMs:Long)

data class ClearanceResult(val stop:Boolean,val speedCapMps:Double,val minClearanceM:Double,val reason:String?)

/**
 * Speed policy from live sensors. Invalid or stale data stops the vehicle (no echo != free space).
 * Lidar points entirely behind the footprint with respect to the direction of travel (forward, reverse,
 * sideways or diagonal) are ignored; while rotating or standing still every point counts.
 */
class ClearancePolicy(val robot:RobotGeometry,val thresholds:ClearanceThresholds=ClearanceThresholds()) {
    fun evaluate(linear:Double,angular:Double,ranges:List<RangeReading>,lidar:LidarScan?,nowMs:Long,lateral:Double=0.0):ClearanceResult {
        val t=thresholds
        if(ranges.size!=WireProtocol.ULTRASONIC_COUNT || ranges.any { !it.valid || it.ageMs<0 || it.ageMs>=t.rangeFreshnessMs || !it.clearanceM.isFinite() })
            return ClearanceResult(true,0.0,0.0,"测距无效或过期")
        var minimum=ranges.minOf { it.clearanceM }
        val lidarAge=lidar?.let { nowMs-it.capturedMs }
        if(lidar==null || lidarAge==null || lidarAge<0 || lidarAge>=t.lidarFreshnessMs) {
            if(t.lidarRequired) return ClearanceResult(true,0.0,minimum,"雷达数据缺失或过期")
        } else {
            val speed=hypot(linear,lateral)
            val relevant=if(speed<1e-4 || abs(angular)>1e-6) lidar.bodyPoints else {
                val dx=linear/speed; val dy=lateral/speed
                val trailing=robot.bodyCorners.minOf { it.x*dx+it.y*dy }
                lidar.bodyPoints.filter { it.x*dx+it.y*dy>=trailing-0.05 }
            }
            relevant.minOfOrNull { robot.bodyDistance(it) }?.let { minimum=min(minimum,it) }
        }
        return when {
            minimum<=t.criticalM -> ClearanceResult(true,0.0,minimum,"外廓净距达到危险阈值")
            minimum<=t.stopM -> ClearanceResult(true,0.0,minimum,"外廓净距达到停止阈值")
            minimum<=t.slowM -> ClearanceResult(false,t.slowSpeedMps,minimum,null)
            else -> ClearanceResult(false,robot.maxEnvelopeSpeedMps,minimum,null)
        }
    }
}
