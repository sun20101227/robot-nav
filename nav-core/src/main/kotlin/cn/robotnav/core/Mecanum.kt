package cn.robotnav.core

/**
 * Four mecanum wheels, X-configuration rollers seen from above; wheel order FL, FR, RL, RR (same as the
 * STATUS encoders and firmware mecanum.cpp). leverM = half wheelbase + half track (lx + ly), measured.
 *   FL = vx - vy - lever*w   FR = vx + vy + lever*w   RL = vx + vy - lever*w   RR = vx - vy + lever*w
 */
class MecanumKinematics(val leverM:Double=0.40) {
    init { require(leverM.isFinite() && leverM in 0.05..2.0) }
    /** Wheel surface speeds (m/s) for a body twist about the centre. */
    fun wheelSpeeds(c:MotionCommand):DoubleArray {
        val r=c.angularRadps*leverM; val vx=c.linearMps; val vy=c.lateralMps
        return doubleArrayOf(vx-vy-r,vx+vy+r,vx+vy-r,vx-vy+r)
    }
    /** Least-squares body twist from four wheel surface speeds (or distances: then a body displacement). */
    fun twist(w:DoubleArray):MotionCommand {
        require(w.size==WireProtocol.WHEEL_COUNT && w.all { it.isFinite() })
        val (fl,fr,rl,rr)=w.toList()
        return MotionCommand((fl+fr+rl+rr)/4,(-fl+fr-rl+rr)/(4*leverM),(-fl+fr+rl-rr)/4)
    }
}

/** Pose after holding a body twist for dtS (midpoint heading); valid for any vx, vy (reverse/lateral) and omega. */
fun integrateTwist(p:Pose2,c:MotionCommand,dtS:Double):Pose2 {
    val mid=p.yaw+c.angularRadps*dtS/2
    val dx=(c.linearMps*kotlin.math.cos(mid)-c.lateralMps*kotlin.math.sin(mid))*dtS
    val dy=(c.linearMps*kotlin.math.sin(mid)+c.lateralMps*kotlin.math.cos(mid))*dtS
    return Pose2(p.x+dx,p.y+dy,wrapAngle(p.yaw+c.angularRadps*dtS))
}
