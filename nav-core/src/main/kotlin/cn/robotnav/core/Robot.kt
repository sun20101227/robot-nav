package cn.robotnav.core

import kotlin.math.*

/**
 * Rectangular footprint in the body frame. The pose origin is the rotation centre: x forward, y left.
 * The rear edge is at -axleFromRearM, the front edge at lengthM - axleFromRearM. With four mecanum wheels
 * the rotation centre is the geometric centre (axleFromRearM = lengthM/2, the default). Defaults follow the
 * 700x600 mm concept outline; real values (including the big-screen overhang) must come from measurement.
 */
data class RobotGeometry(val lengthM:Double=0.70,val widthM:Double=0.60,val axleFromRearM:Double=0.35,
    val marginM:Double=0.10,val maxEnvelopeSpeedMps:Double=0.10,val minTurnRadiusM:Double=0.60,
    val allowInPlaceRotation:Boolean=false) {
    init {
        require(lengthM.isFinite() && lengthM in 0.1..2.0 && widthM.isFinite() && widthM in 0.1..2.0)
        require(axleFromRearM.isFinite() && axleFromRearM in 0.0..lengthM)
        require(marginM.isFinite() && marginM in 0.01..1.0)
        require(maxEnvelopeSpeedMps.isFinite() && maxEnvelopeSpeedMps>0 && maxEnvelopeSpeedMps<=0.10)
        require(minTurnRadiusM.isFinite() && minTurnRadiusM in 0.2..5.0)
    }
    val rearX get()= -axleFromRearM
    val frontX get()= lengthM-axleFromRearM
    val halfWidth get()= widthM/2
    /** Farthest footprint point from the rotation centre: bounds every point's speed by |v|+|w|*R. */
    val envelopeRadiusM get()= hypot(max(frontX,axleFromRearM),halfWidth)
    val maxInPlaceYawRate get()= maxEnvelopeSpeedMps/envelopeRadiusM
    val bodyCorners:List<Vec2> get()= listOf(Vec2(rearX,-halfWidth),Vec2(frontX,-halfWidth),Vec2(frontX,halfWidth),Vec2(rearX,halfWidth))
    fun corners(pose:Pose2):List<Vec2> = bodyCorners.map { pose.transform(it) }
    /** Upper bound on any footprint point's speed for a body twist; the envelope rule compares this to the limit. */
    fun envelopeSpeed(linear:Double,angular:Double,lateral:Double=0.0)= hypot(linear,lateral)+abs(angular)*envelopeRadiusM
    /** Circles covering the rectangle (centres on the body x axis), used for conservative fast checks. */
    val coverCircleCount get()= max(2,ceil(lengthM/widthM).toInt()+1)
    val coverRadius get()= hypot(halfWidth,lengthM/(2.0*coverCircleCount))
    fun coverCentres(pose:Pose2):List<Vec2> = (0 until coverCircleCount).map { i ->
        pose.transform(Vec2(rearX+lengthM*(i+0.5)/coverCircleCount,0.0)) }
    /** Distance from a body-frame point to the footprint (0 when inside). */
    fun bodyDistance(p:Vec2):Double {
        val dx=max(max(rearX-p.x,p.x-frontX),0.0); val dy=max(abs(p.y)-halfWidth,0.0)
        return hypot(dx,dy)
    }
}

fun Pose2.transform(p:Vec2)=Vec2(x+cos(yaw)*p.x-sin(yaw)*p.y,y+sin(yaw)*p.x+cos(yaw)*p.y)
fun Pose2.toBody(p:Vec2):Vec2 { val dx=p.x-x; val dy=p.y-y; return Vec2(cos(yaw)*dx+sin(yaw)*dy,-sin(yaw)*dx+cos(yaw)*dy) }

/**
 * Distance (m) from each cell centre to the nearest boundary/obstacle edge; 0 outside free space.
 * Queries subtract half a cell diagonal so they never over-estimate clearance.
 */
class DistanceField(val map:MapData) {
    val minX=map.boundary.minOf { it.x }; val minY=map.boundary.minOf { it.y }
    val res=map.resolutionM
    val width=ceil((map.boundary.maxOf { it.x }-minX)/res).toInt()
    val height=ceil((map.boundary.maxOf { it.y }-minY)/res).toInt()
    private val allEdges=edges(map.boundary)+map.obstacles.flatMap { edges(it) }
    private val halfDiagonal=res*sqrt(2.0)/2
    init { require(width.toLong()*height*allEdges.size<=40_000_000L) { "地图过大：距离场计算超出上限" } }
    private val field=FloatArray(width*height) { i ->
        val p=Vec2(minX+(i%width+0.5)*res,minY+(i/width+0.5)*res)
        if(!inside(p,map.boundary) || map.obstacles.any { inside(p,it) }) 0f
        else allEdges.minOf { (a,b)->pointSegmentDistance(p,a,b) }.toFloat()
    }
    fun cellOf(p:Vec2):Int? {
        val cx=floor((p.x-minX)/res).toInt(); val cy=floor((p.y-minY)/res).toInt()
        return if(cx in 0 until width && cy in 0 until height) cy*width+cx else null
    }
    fun cellCentre(id:Int)=Vec2(minX+(id%width+0.5)*res,minY+(id/width+0.5)*res)
    fun raw(id:Int)=field[id].toDouble()
    /** Conservative clearance at an arbitrary point. */
    fun clearance(p:Vec2):Double { val id=cellOf(p) ?: return 0.0; return max(0.0,field[id]-halfDiagonal) }
}

/** Footprint collision checks against the static map plus optional live points (e.g. lidar). */
class FootprintChecker(val map:MapData,val robot:RobotGeometry,val field:DistanceField=DistanceField(map)) {
    private val mapEdges=edges(map.boundary)+map.obstacles.flatMap { edges(it) }
    /** Conservative and fast: true means certainly free; false means "run the exact check". */
    fun quickFree(pose:Pose2,margin:Double=robot.marginM):Boolean =
        robot.coverCentres(pose).all { field.clearance(it)>robot.coverRadius+margin }
    /** Exact polygon test with the clearance margin. */
    fun exactFree(pose:Pose2,margin:Double=robot.marginM):Boolean {
        val c=robot.corners(pose)
        if(!c.all { inside(it,map.boundary) }) return false
        if(map.obstacles.any { o -> c.any { inside(it,o) } || o.any { inside(it,c) } }) return false
        val fe=edges(c)
        return fe.all { (a,b)-> mapEdges.all { (m,n)->segmentDistance(a,b,m,n)>margin } }
    }
    fun free(pose:Pose2,margin:Double=robot.marginM)=quickFree(pose,margin) || exactFree(pose,margin)
    /** Smallest distance from live points to the footprint at this pose. */
    fun pointClearance(pose:Pose2,points:List<Vec2>):Double =
        points.minOfOrNull { robot.bodyDistance(pose.toBody(it)) } ?: Double.POSITIVE_INFINITY
}
