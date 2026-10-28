package cn.robotnav.core

import kotlin.math.*

data class TrackerConfig(val minLookaheadM:Double=0.25,val maxLookaheadM:Double=0.60,val lookaheadTimeS:Double=4.0,
    val maxAccelMps2:Double=0.10,val maxDecelMps2:Double=0.15,val goalToleranceM:Double=0.05,
    val goalYawToleranceRad:Double=0.08,val maxCrossTrackM:Double=0.25,val rotateThresholdRad:Double=1.0) {
    init {
        require(minLookaheadM>0 && maxLookaheadM>=minLookaheadM && lookaheadTimeS>0)
        require(maxAccelMps2>0 && maxDecelMps2>0 && goalToleranceM>0 && maxCrossTrackM>0)
    }
}

data class TrackOutput(val command:MotionCommand,val arrived:Boolean=false,val fault:String?=null)

/**
 * Regulated pure pursuit for a differential drive whose rotation centre is the rear axle.
 * Every command satisfies |v| + |w|*R <= maxEnvelopeSpeed, never reverses, and slows for
 * curvature, the goal and the external clearance cap. Turning on the spot only when allowed.
 */
class RegulatedPurePursuit(val robot:RobotGeometry,val config:TrackerConfig=TrackerConfig()) : PathTracker {
    private var progress=0
    private var linear=0.0
    private var path:List<TrajectoryPoint> = emptyList()
    override fun reset() { progress=0; linear=0.0; path=emptyList() }

    override fun update(pose:Pose2,trajectory:List<TrajectoryPoint>,dtS:Double,speedCapMps:Double,goalYaw:Double?):TrackOutput {
        if(trajectory.size<2 || !dtS.isFinite() || dtS<=0 || dtS>0.2 || !speedCapMps.isFinite()) { linear=0.0; return TrackOutput(MotionCommand.STOP,fault="跟踪输入无效") }
        if(trajectory!==path) { path=trajectory; progress=0; linear=0.0 }
        // Monotonic progress: search a bounded window ahead so a crossing path cannot pull us back.
        var bestIndex=progress; var bestDistance=Double.POSITIVE_INFINITY
        for(i in progress until min(path.size,progress+80)) {
            val d=pose.position.distance(path[i].pose.position)
            if(d<bestDistance-1e-12) { bestDistance=d; bestIndex=i }
        }
        progress=bestIndex
        if(bestDistance>config.maxCrossTrackM) return stop("偏离路径 %.2f m".format(bestDistance))
        val last=path.last()
        val toGoal=pose.position.distance(last.pose.position)
        val atEnd=progress>=path.lastIndex-1 || (toGoal<=config.goalToleranceM && last.s-path[progress].s<=config.goalToleranceM*2)
        if(atEnd && toGoal<=config.goalToleranceM) {
            val err=if(goalYaw==null) 0.0 else wrapAngle(goalYaw-pose.yaw)
            if(abs(err)<=config.goalYawToleranceRad || !robot.allowInPlaceRotation) { linear=0.0; return TrackOutput(MotionCommand.STOP,arrived=true) }
            return rotate(err)
        }
        // Pending in-place turn on the planned path.
        val next=path[min(progress+1,path.lastIndex)]
        if(next.inPlace) {
            var j=progress+1
            while(j<path.lastIndex && path[j+1].inPlace) j++
            val err=wrapAngle(path[j].pose.yaw-pose.yaw)
            if(abs(err)<=0.03) { progress=j; return TrackOutput(MotionCommand.STOP) }
            return rotate(err)
        }
        val lookahead=(linear*config.lookaheadTimeS).coerceIn(config.minLookaheadM,config.maxLookaheadM)
        val target=path.subList(progress,path.size).firstOrNull { it.pose.position.distance(pose.position)>=lookahead && !it.inPlace } ?: last
        val local=pose.toBody(target.pose.position)
        val bearing=atan2(local.y,local.x)
        if(abs(bearing)>config.rotateThresholdRad && robot.allowInPlaceRotation) return rotate(bearing)
        val l2=local.x*local.x+local.y*local.y
        val maxCurvature=2.0/robot.minTurnRadiusM
        val curvature=(if(l2<1e-9) 0.0 else 2*local.y/l2).coerceIn(-maxCurvature,maxCurvature)
        val remaining=max(0.0,last.s-path[progress].s)+bestDistance
        val vEnvelope=robot.maxEnvelopeSpeedMps/(1+abs(curvature)*robot.envelopeRadiusM)
        val vApproach=sqrt(2*config.maxDecelMps2*max(0.0,remaining-config.goalToleranceM*0.5))
        val desired=minOf(vEnvelope,vApproach,max(0.0,speedCapMps))
        // Accelerate gently; slow down at once (curvature, goal approach and safety caps all mean "less").
        linear=if(desired>linear) min(desired,linear+config.maxAccelMps2*dtS) else desired
        return TrackOutput(bounded(linear,linear*curvature))
    }

    private fun rotate(err:Double):TrackOutput {
        linear=0.0
        val w=sign(err)*min(robot.maxInPlaceYawRate,1.2*abs(err))
        return TrackOutput(bounded(0.0,w))
    }
    private fun stop(reason:String):TrackOutput { linear=0.0; return TrackOutput(MotionCommand.STOP,fault=reason) }
    /** Final guard: scale to the envelope limit (never trust upstream arithmetic). */
    private fun bounded(v:Double,w:Double):MotionCommand {
        val e=robot.envelopeSpeed(v,w)
        val scale=if(e>robot.maxEnvelopeSpeedMps) robot.maxEnvelopeSpeedMps/e else 1.0
        return MotionCommand(max(0.0,v*scale),w*scale)
    }
}
