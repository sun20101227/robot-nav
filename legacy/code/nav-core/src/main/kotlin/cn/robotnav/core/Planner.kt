package cn.robotnav.core

import java.util.PriorityQueue
import kotlin.math.*

/** Obstacles and boundary expanded/contracted by full vehicle circumcircle + margin. */
class GridMap(val data:MapData) {
    val minX=data.boundary.minOf { it.x }; val maxX=data.boundary.maxOf { it.x }
    val minY=data.boundary.minOf { it.y }; val maxY=data.boundary.maxOf { it.y }
    val width=ceil((maxX-minX)/data.resolutionM).toInt()
    val height=ceil((maxY-minY)/data.resolutionM).toInt()
    private val clearance=data.vehicle.clearanceM
    private val allEdges=edges(data.boundary)+data.obstacles.flatMap { edges(it) }
    fun isPointFree(p:Vec2):Boolean = inside(p,data.boundary) &&
        data.obstacles.none { inside(p,it) } &&
        allEdges.all { (a,b)->pointSegmentDistance(p,a,b)>clearance+1e-9 }
    /** Exact segment-edge distance, not sparse samples that skip small obstacles. */
    fun isSegmentFree(a:Vec2,b:Vec2):Boolean = isPointFree(a) && isPointFree(b) &&
        allEdges.all { (c,d)->segmentDistance(a,b,c,d)>clearance+1e-9 }
    fun center(x:Int,y:Int)=Vec2(minX+(x+0.5)*data.resolutionM,minY+(y+0.5)*data.resolutionM)
    fun cell(p:Vec2):Pair<Int,Int> = floor((p.x-minX)/data.resolutionM).toInt() to
        floor((p.y-minY)/data.resolutionM).toInt()
    private val free by lazy { BooleanArray(width*height) { i->isPointFree(center(i%width,i/width)) } }
    fun freeCell(x:Int,y:Int):Boolean = x in 0 until width && y in 0 until height && free[y*width+x]
}
data class PlanResult(val path:List<Vec2>,val error:String?=null) { val success get()=error==null && path.isNotEmpty() }
class AStarPlanner(val grid:GridMap) {
    private data class Node(val id:Int,val g:Double,val f:Double)
    fun plan(start:Vec2,goal:Vec2):PlanResult {
        if (!grid.isPointFree(start)) return PlanResult(emptyList(),"起点不满足整车净空")
        if (!grid.isPointFree(goal)) return PlanResult(emptyList(),"目标不满足整车净空")
        if (grid.isSegmentFree(start,goal)) return PlanResult(listOf(start,goal))
        val (sx,sy)=grid.cell(start); val (gx,gy)=grid.cell(goal)
        if (!grid.freeCell(sx,sy) || !grid.freeCell(gx,gy)) return PlanResult(emptyList(),"起终点栅格不可用")
        if (!grid.isSegmentFree(start,grid.center(sx,sy)) || !grid.isSegmentFree(grid.center(gx,gy),goal))
            return PlanResult(emptyList(),"起终点无法安全连接栅格")
        val n=grid.width*grid.height; val previous=IntArray(n){-1}; val g=DoubleArray(n){Double.POSITIVE_INFINITY}
        val begin=sy*grid.width+sx; val end=gy*grid.width+gx
        val open=PriorityQueue<Node>(compareBy<Node> { it.f }.thenBy { it.id })
        g[begin]=0.0; open.add(Node(begin,0.0,hypot((gx-sx).toDouble(),(gy-sy).toDouble())))
        while(open.isNotEmpty()) {
            val node=open.remove(); if(node.g>g[node.id]) continue
            if(node.id==end) {
                val raw=mutableListOf<Vec2>(); var id=end
                while(id!=-1) { raw.add(grid.center(id%grid.width,id/grid.width)); id=previous[id] }
                raw.reverse(); raw.add(0,start); raw.add(goal)
                val result=mutableListOf(raw.first()); var i=0
                while(i<raw.lastIndex) {
                    var j=raw.lastIndex
                    while(j>i+1 && !grid.isSegmentFree(raw[i],raw[j])) j--
                    if(!grid.isSegmentFree(raw[i],raw[j])) return PlanResult(emptyList(),"路径碰撞复查失败")
                    result.add(raw[j]); i=j
                }
                return PlanResult(result)
            }
            val x=node.id%grid.width; val y=node.id/grid.width
            for(dy in -1..1) for(dx in -1..1) {
                if(dx==0 && dy==0) continue
                val nx=x+dx; val ny=y+dy
                if(!grid.freeCell(nx,ny)) continue
                if(dx!=0 && dy!=0 && (!grid.freeCell(x+dx,y) || !grid.freeCell(x,y+dy))) continue
                if(!grid.isSegmentFree(grid.center(x,y),grid.center(nx,ny))) continue
                val id=ny*grid.width+nx; val cost=node.g+if(dx==0 || dy==0) 1.0 else sqrt(2.0)
                if(cost<g[id]) {
                    g[id]=cost; previous[id]=node.id
                    open.add(Node(id,cost,cost+hypot((gx-nx).toDouble(),(gy-ny).toDouble())))
                }
            }
        }
        return PlanResult(emptyList(),"无可行路径")
    }
}
/** Body twist: linear = vx (forward), lateral = vy (left, mecanum only), angular = omega (CCW). */
data class MotionCommand(val linearMps:Double,val angularRadps:Double,val lateralMps:Double=0.0) {
    init { require(linearMps.isFinite() && angularRadps.isFinite() && lateralMps.isFinite()) }
    companion object { val STOP=MotionCommand(0.0,0.0) }
}
/** Simulation follower. Real turn coverage, PID and tracking watchdog remain hardware gates. */
class PathFollower(val vehicle:VehicleConfig) {
    private var waypoint=1
    private var speed=0.0
    private var lastPath:List<Vec2> = emptyList()
    fun reset() { waypoint=1; speed=0.0; lastPath=emptyList() }
    fun update(pose:Pose2,path:List<Vec2>,dtSeconds:Double):MotionCommand {
        if(path.size<2 || !dtSeconds.isFinite() || dtSeconds<=0 || dtSeconds>0.2) { reset(); return MotionCommand.STOP }
        if(path!=lastPath) { reset(); lastPath=path }
        if(pose.position.distance(path.last())<=0.08) { speed=0.0; return MotionCommand.STOP }
        while(waypoint<path.lastIndex && pose.position.distance(path[waypoint])<0.08) waypoint++
        val target=path[waypoint.coerceAtMost(path.lastIndex)]
        val angle=wrapAngle(atan2(target.y-pose.y,target.x-pose.x)-pose.yaw)
        val w=(1.5*angle).coerceIn(-vehicle.maxYawRateRadps,vehicle.maxYawRateRadps)
        // Stop before turning; circumcircle planning is necessary but not a sensor coverage proof.
        val desired=if(abs(angle)>0.12) 0.0 else min(vehicle.maxSpeedMps,
            min(0.6*pose.position.distance(target),0.5*pose.position.distance(path.last())))
        // Immediate requested slowdown is conservative; physical braking is not modelled here.
        speed=if(desired<speed) desired else min(desired,speed+vehicle.maxAccelMps2*dtSeconds)
        val envelope = speed + abs(w) * vehicle.radiusM
        val scale = if (envelope > vehicle.maxSpeedMps) vehicle.maxSpeedMps / envelope else 1.0
        speed *= scale
        return MotionCommand(speed,w * scale)
    }
}
