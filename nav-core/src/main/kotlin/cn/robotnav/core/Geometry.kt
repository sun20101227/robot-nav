package cn.robotnav.core

import kotlin.math.*

/** Metres, radians, right-handed ground plane; yaw is counter-clockwise. */
data class Vec2(val x: Double, val y: Double) {
    init { require(x.isFinite() && y.isFinite()) { "Non-finite point" } }
    fun distance(other: Vec2) = hypot(x - other.x, y - other.y)
}
data class Pose2(val x: Double, val y: Double, val yaw: Double) {
    init { require(x.isFinite() && y.isFinite() && yaw.isFinite()) }
    val position: Vec2 get() = Vec2(x, y)
    /** this = T_world_parent, other = T_parent_child -> T_world_child */
    fun compose(other: Pose2): Pose2 = Pose2(
        x + cos(yaw) * other.x - sin(yaw) * other.y,
        y + sin(yaw) * other.x + cos(yaw) * other.y, wrapAngle(yaw + other.yaw))
    fun inverse(): Pose2 = Pose2(-cos(yaw) * x - sin(yaw) * y,
        sin(yaw) * x - cos(yaw) * y, wrapAngle(-yaw))
}
fun wrapAngle(value: Double): Double {
    require(value.isFinite())
    val r = (value + PI) % (2 * PI)
    return (if (r < 0) r + 2 * PI else r) - PI
}
internal fun cross(a: Vec2, b: Vec2, c: Vec2): Double =
    (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
internal fun pointSegmentDistance(p: Vec2, a: Vec2, b: Vec2): Double {
    val dx = b.x - a.x; val dy = b.y - a.y
    val denominator = dx * dx + dy * dy
    if (denominator <= 1e-20) return p.distance(a)
    val t = (((p.x-a.x)*dx+(p.y-a.y)*dy)/denominator).coerceIn(0.0, 1.0)
    return hypot(p.x-a.x-t*dx, p.y-a.y-t*dy)
}
internal fun intersects(a: Vec2, b: Vec2, c: Vec2, d: Vec2): Boolean {
    val c1 = cross(a,b,c); val c2 = cross(a,b,d)
    val c3 = cross(c,d,a); val c4 = cross(c,d,b)
    if (((c1 > 0 && c2 < 0) || (c1 < 0 && c2 > 0)) &&
        ((c3 > 0 && c4 < 0) || (c3 < 0 && c4 > 0))) return true
    return (abs(c1)<1e-10 && pointSegmentDistance(c,a,b)<1e-9) ||
        (abs(c2)<1e-10 && pointSegmentDistance(d,a,b)<1e-9) ||
        (abs(c3)<1e-10 && pointSegmentDistance(a,c,d)<1e-9) ||
        (abs(c4)<1e-10 && pointSegmentDistance(b,c,d)<1e-9)
}
internal fun segmentDistance(a:Vec2,b:Vec2,c:Vec2,d:Vec2):Double =
    if (intersects(a,b,c,d)) 0.0 else minOf(pointSegmentDistance(a,c,d),
        pointSegmentDistance(b,c,d),pointSegmentDistance(c,a,b),pointSegmentDistance(d,a,b))
internal fun edges(p:List<Vec2>) = p.indices.map { p[it] to p[(it+1)%p.size] }
internal fun inside(p:Vec2, polygon:List<Vec2>):Boolean {
    var result=false
    for ((a,b) in edges(polygon)) {
        if (pointSegmentDistance(p,a,b)<1e-9) return true
        if ((a.y>p.y)!=(b.y>p.y) && p.x<(b.x-a.x)*(p.y-a.y)/(b.y-a.y)+a.x) result=!result
    }
    return result
}
internal fun validatePolygon(p:List<Vec2>) {
    require(p.size in 3..256) { "Polygon needs 3..256 vertices" }
    require(p.all { abs(it.x)<=1000 && abs(it.y)<=1000 }) { "Map out of prototype bounds" }
    val es=edges(p)
    require(es.all { (a,b)->a.distance(b)>1e-6 }) { "Repeated vertex" }
    require(abs(es.sumOf { (a,b)->a.x*b.y-b.x*a.y })>1e-8) { "Degenerate polygon" }
    for (i in es.indices) for (j in i+1 until es.size) {
        if (j==i+1 || (i==0 && j==es.lastIndex)) continue
        require(!intersects(es[i].first,es[i].second,es[j].first,es[j].second)) { "Self-intersecting polygon" }
    }
}
