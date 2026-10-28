package cn.robotnav.core

import kotlin.math.*

/**
 * Escort mode: follow a person wearing a dedicated AprilTag badge (an id that is NOT a map tag).
 * Off unless configured. The car keeps distanceM (+/- deadbandM) to the badge and faces it (keeping it in the
 * camera view): it approaches when farther, backs off slowly when the wearer steps closer (only if the space
 * behind is clear, otherwise it holds), holds when the badge is unseen for lostHoldMs and leaves follow mode
 * after giveUpMs. All normal running checks (clearance, lidar, rollout, MCU) still apply.
 */
data class FollowConfig(val enabled:Boolean=false,val tagId:Int=500,val distanceM:Double=1.5,val minDistanceM:Double=1.0,
    val deadbandM:Double=0.10,val lostHoldMs:Long=500,val giveUpMs:Long=5000,val gain:Double=0.5) {
    init {
        require(tagId in 0..4095 && distanceM in 0.8..4.0 && minDistanceM in 0.5..distanceM && deadbandM in 0.02..0.5)
        require(lostHoldMs in 100..2000 && giveUpMs in lostHoldMs..60_000 && gain in 0.05..5.0)
    }
}

/** Badge position in the map frame, stamped with the camera capture time. */
data class FollowTarget(val world:Vec2,val capturedMs:Long)

class FollowController(val robot:RobotGeometry,val config:FollowConfig) {
    /**
     * Body twist toward (or away from) the badge, or a hold (zero translation, still turning to face it), with a
     * reason. clear() vets a candidate (rollout against map and lidar); when the direct line is not clear the
     * controller tries directions up to 60 deg either side, and holds rather than squeeze past an obstacle.
     */
    fun command(pose:Pose2,target:Vec2,speedCapMps:Double,clear:(MotionCommand)->Boolean={ true }):Pair<MotionCommand,String?> {
        val dx=target.x-pose.x; val dy=target.y-pose.y; val d=hypot(dx,dy)
        if(d<1e-6) return MotionCommand.STOP to "跟随对象位置异常"
        val yawErr=wrapAngle(atan2(dy,dx)-pose.yaw)
        // Turning at full rate would use the whole envelope; only do that when the badge is about to leave the view.
        val wMax=robot.maxInPlaceYawRate*(if(abs(yawErr)>0.5) 1.0 else 0.5)
        val w=(1.5*yawErr).coerceIn(-wMax,wMax)
        val gap=d-config.distanceM
        if(abs(gap)<=config.deadbandM) return bounded(0.0,0.0,w) to "已在跟随距离内"
        val away=gap<0
        val budget=max(0.0,robot.maxEnvelopeSpeedMps-abs(w)*robot.envelopeRadiusM)
        val speed=minOf(config.gain*abs(gap),max(0.0,speedCapMps),budget)
        val c=cos(pose.yaw); val s=sin(pose.yaw); val base=atan2(dy,dx)+(if(away) PI else 0.0)
        for(dev in DEVIATIONS) {
            val wx=cos(base+dev)*speed; val wy=sin(base+dev)*speed
            val cmd=bounded(c*wx+s*wy,-s*wx+c*wy,w)
            if(clear(cmd)) return cmd to when {
                away && dev==0.0 -> "离跟随对象太近，正在后退"
                away -> "后退并绕开障碍"
                dev==0.0 -> null
                else -> "绕开障碍跟随"
            }
        }
        return bounded(0.0,0.0,w) to when {
            d<config.minDistanceM -> "离跟随对象太近，后方无空间，原地等待"
            away -> "后方空间不足，原地等待"
            else -> "前方空间不足，原地等待"
        }
    }
    private companion object { val DEVIATIONS=listOf(0.0,0.26,-0.26,0.52,-0.52,0.79,-0.79,1.05,-1.05) }
    private fun bounded(vx:Double,vy:Double,w:Double):MotionCommand {
        val e=robot.envelopeSpeed(vx,w,vy)
        val k=if(e>robot.maxEnvelopeSpeedMps) robot.maxEnvelopeSpeedMps/e else 1.0
        return MotionCommand(vx*k,w*k,vy*k)
    }
}
