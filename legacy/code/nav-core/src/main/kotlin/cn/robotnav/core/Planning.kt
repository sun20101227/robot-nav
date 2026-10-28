package cn.robotnav.core

import java.util.PriorityQueue
import kotlin.math.*

/** One sample of a planned path; pose is the rotation centre. inPlace marks a turn-on-the-spot sample. */
data class TrajectoryPoint(val pose:Pose2,val curvature:Double,val s:Double,val inPlace:Boolean=false)

data class PathPlan(val points:List<TrajectoryPoint>,val error:String?=null) {
    val success get()= error==null && points.size>=2
    val length get()= points.lastOrNull()?.s ?: 0.0
}

internal fun mod2pi(a:Double):Double { val r=a%(2*PI); return if(r<0) r+2*PI else r }

/** Advance along a constant-curvature arc (k=0 is a straight line). */
internal fun advance(p:Pose2,k:Double,ds:Double):Pose2 {
    if(abs(k)<1e-12) return Pose2(p.x+ds*cos(p.yaw),p.y+ds*sin(p.yaw),p.yaw)
    val yaw=p.yaw+k*ds
    return Pose2(p.x+(sin(yaw)-sin(p.yaw))/k,p.y-(cos(yaw)-cos(p.yaw))/k,wrapAngle(yaw))
}

/** Forward-only shortest path with bounded curvature. Automatic navigation stays forward-only until holonomic planning (plan v5, V8). */
class DubinsPath(val curvatures:DoubleArray,val lengths:DoubleArray) {
    val length get()= lengths.sum()
    fun sample(start:Pose2,step:Double,s0:Double=0.0):List<TrajectoryPoint> {
        val out=mutableListOf(TrajectoryPoint(start,curvatures.first(),s0))
        var pose=start; var s=s0
        for(i in curvatures.indices) {
            var remaining=lengths[i]
            while(remaining>1e-9) {
                val ds=min(step,remaining); pose=advance(pose,curvatures[i],ds); s+=ds; remaining-=ds
                out.add(TrajectoryPoint(pose,curvatures[i],s))
            }
        }
        return out
    }
    companion object {
        fun shortest(start:Pose2,goal:Pose2,radius:Double):DubinsPath? {
            require(radius>0)
            val dx=goal.x-start.x; val dy=goal.y-start.y
            val d=hypot(dx,dy)/radius; val th=mod2pi(atan2(dy,dx))
            val a=mod2pi(start.yaw-th); val b=mod2pi(goal.yaw-th)
            val sa=sin(a); val sb=sin(b); val ca=cos(a); val cb=cos(b); val cab=cos(a-b)
            val k=1/radius
            val candidates=mutableListOf<Pair<DoubleArray,DoubleArray>>()
            fun add(types:DoubleArray,t:Double,p:Double,q:Double) {
                if(t.isFinite() && p.isFinite() && q.isFinite()) candidates.add(types to doubleArrayOf(t*radius,p*radius,q*radius))
            }
            run { // LSL
                val p2=2+d*d-2*cab+2*d*(sa-sb)
                if(p2>=0) { val t1=atan2(cb-ca,d+sa-sb); add(doubleArrayOf(k,0.0,k),mod2pi(-a+t1),sqrt(p2),mod2pi(b-t1)) }
            }
            run { // RSR
                val p2=2+d*d-2*cab+2*d*(sb-sa)
                if(p2>=0) { val t1=atan2(ca-cb,d-sa+sb); add(doubleArrayOf(-k,0.0,-k),mod2pi(a-t1),sqrt(p2),mod2pi(-b+t1)) }
            }
            run { // LSR
                val p2=-2+d*d+2*cab+2*d*(sa+sb)
                if(p2>=0) { val p=sqrt(p2); val t2=atan2(-ca-cb,d+sa+sb)-atan2(-2.0,p)
                    add(doubleArrayOf(k,0.0,-k),mod2pi(-a+t2),p,mod2pi(-mod2pi(b)+t2)) }
            }
            run { // RSL
                val p2=-2+d*d+2*cab-2*d*(sa+sb)
                if(p2>=0) { val p=sqrt(p2); val t2=atan2(ca+cb,d-sa-sb)-atan2(2.0,p)
                    add(doubleArrayOf(-k,0.0,k),mod2pi(a-t2),p,mod2pi(b-t2)) }
            }
            run { // RLR
                val tmp=(6-d*d+2*cab+2*d*(sa-sb))/8
                if(abs(tmp)<=1) { val p=mod2pi(2*PI-acos(tmp)); val t=mod2pi(a-atan2(ca-cb,d-sa+sb)+p/2)
                    add(doubleArrayOf(-k,k,-k),t,p,mod2pi(a-b-t+p)) }
            }
            run { // LRL
                val tmp=(6-d*d+2*cab+2*d*(sb-sa))/8
                if(abs(tmp)<=1) { val p=mod2pi(2*PI-acos(tmp)); val t=mod2pi(-a-atan2(ca-cb,d+sa-sb)+p/2)
                    add(doubleArrayOf(k,-k,k),t,p,mod2pi(mod2pi(b)-a-t+p)) }
            }
            // Keep only candidates whose integrated end really matches the goal (guards formula slips).
            return candidates.map { (types,lens)->DubinsPath(types,lens) }.sortedBy { it.length }.firstOrNull { path ->
                var p=start
                for(i in path.curvatures.indices) p=advance(p,path.curvatures[i],path.lengths[i])
                hypot(p.x-goal.x,p.y-goal.y)<1e-6*max(1.0,radius) && abs(wrapAngle(p.yaw-goal.yaw))<1e-6
            }
        }
    }
}

data class PlannerConfig(val headingBins:Int=72,val stepM:Double=0.10,val sampleM:Double=0.05,val heuristicWeight:Double=1.5,
    val maxExpansions:Int=200_000,val budgetMs:Long=3000,val turnPenalty:Double=0.15,
    val preferredClearanceM:Double=0.35,val clearanceWeight:Double=1.5,val rotatePenalty:Double=0.5,
    val goalToleranceM:Double=0.05,val goalYawToleranceRad:Double=0.08,val analyticRangeM:Double=3.0) {
    init {
        require(headingBins in 16..360 && stepM in 0.02..0.5 && sampleM>0 && sampleM<=stepM)
        require(maxExpansions in 100..5_000_000 && budgetMs in 10..60_000 && heuristicWeight in 1.0..5.0)
    }
}

/**
 * Hybrid A*: searches (x, y, heading) with forward arcs no tighter than the minimum turn radius,
 * checks the true rectangular footprint, and finishes with an analytic Dubins connection.
 * Heuristic = max(obstacle-aware 2D distance, straight-line distance), both lower bounds of path length.
 */
class HybridPlanner(val map:MapData,val robot:RobotGeometry,val config:PlannerConfig=PlannerConfig(),
    val checker:FootprintChecker=FootprintChecker(map,robot)) : PathPlanner {
    private val field get()=checker.field
    private class Node(val pose:Pose2,val g:Double,val f:Double,val parent:Int,val samples:List<TrajectoryPoint>)
    override var lastExpansions=0; private set

    override fun plan(start:Pose2,goal:Vec2,goalYaw:Double?,cancelled:()->Boolean):PathPlan {
        if(!checker.exactFree(start)) return PathPlan(emptyList(),"起点处整车外廓不满足净空")
        if(goalYaw!=null) {
            require(goalYaw.isFinite())
            if(!checker.exactFree(Pose2(goal.x,goal.y,goalYaw))) return PathPlan(emptyList(),"目标朝向下整车外廓不满足净空")
        } else if(field.clearance(goal)<robot.halfWidth) return PathPlan(emptyList(),"目标点附近空间不足以停车")
        val heuristic=holonomicHeuristic(goal) ?: return PathPlan(emptyList(),"目标不在可通行区域内")
        // Weighted A*: trades a little optimality for far fewer expansions (paths stay collision-checked).
        fun h(p:Pose2):Double {
            val id=field.cellOf(p.position) ?: return Double.POSITIVE_INFINITY
            return config.heuristicWeight*max(heuristic[id],p.position.distance(goal))
        }
        if(h(start).isInfinite()) return PathPlan(emptyList(),"无可行路径：起点与目标不连通")
        val deadline=System.nanoTime()+config.budgetMs*1_000_000
        val nodes=ArrayList<Node>(); val best=HashMap<Long,Double>()
        val open=PriorityQueue<Int>(compareBy<Int> { nodes[it].f }.thenBy { it })
        nodes.add(Node(start,0.0,h(start),-1,listOf(TrajectoryPoint(start,0.0,0.0)))); open.add(0)
        best[key(start)]=0.0
        val r=robot.minTurnRadiusM
        val curvatures=doubleArrayOf(0.0,0.5/r,-0.5/r,1/r,-1/r)
        lastExpansions=0
        var closestTried=Double.POSITIVE_INFINITY
        while(open.isNotEmpty()) {
            if(++lastExpansions>config.maxExpansions) return PathPlan(emptyList(),"规划超出搜索上限，未找到路径")
            if(lastExpansions%512==0 && (System.nanoTime()>deadline || cancelled())) return PathPlan(emptyList(),"规划超时或已取消")
            val index=open.poll(); val node=nodes[index]
            if(node.g>(best[key(node.pose)] ?: Double.POSITIVE_INFINITY)+1e-9) continue
            if(reached(node.pose,goal,goalYaw)) return finish(nodes,index,null)
            // Analytic Dubins connection is expensive (many sampled candidates): try it when this node is
            // closer to the goal than any node tried before, plus a periodic retry.
            val distance=node.pose.position.distance(goal)
            if(distance<=config.analyticRangeM && (distance<closestTried-0.05 || lastExpansions%64==1)) {
                closestTried=min(closestTried,distance)
                val tail=analytic(node.pose,goal,goalYaw)
                if(tail!=null) return finish(nodes,index,tail)
            }
            for(k in curvatures) {
                val samples=primitive(node.pose,k) ?: continue
                val end=samples.last().pose
                val cost=node.g+config.stepM*(1+config.turnPenalty*abs(k)*r)+clearancePenalty(end)
                push(nodes,open,best,Node(end,cost,cost+h(end),index,samples))
            }
            if(robot.allowInPlaceRotation) for(dir in doubleArrayOf(1.0,-1.0)) {
                val samples=rotation(node.pose,dir*6*PI/config.headingBins) ?: continue
                val end=samples.last().pose
                val cost=node.g+config.rotatePenalty+abs(6*PI/config.headingBins)*robot.envelopeRadiusM
                push(nodes,open,best,Node(end,cost,cost+h(end),index,samples))
            }
        }
        return PathPlan(emptyList(),"无可行路径：障碍、边界或整车外廓阻断通行")
    }

    private fun push(nodes:ArrayList<Node>,open:PriorityQueue<Int>,best:HashMap<Long,Double>,n:Node) {
        val k=key(n.pose)
        if(n.f.isInfinite() || n.g>=(best[k] ?: Double.POSITIVE_INFINITY)) return
        best[k]=n.g; nodes.add(n); open.add(nodes.lastIndex)
    }
    private fun key(p:Pose2):Long {
        val cell=field.cellOf(p.position) ?: return -1
        val bin=(mod2pi(p.yaw)/(2*PI)*config.headingBins).toInt().coerceIn(0,config.headingBins-1)
        return cell.toLong()*config.headingBins+bin
    }
    private fun reached(p:Pose2,goal:Vec2,goalYaw:Double?)= p.position.distance(goal)<=config.goalToleranceM &&
        (goalYaw==null || abs(wrapAngle(p.yaw-goalYaw))<=config.goalYawToleranceRad)
    private fun clearancePenalty(p:Pose2):Double {
        val spare=robot.coverCentres(p).minOf { field.clearance(it) }-robot.coverRadius-robot.marginM
        return if(spare>=config.preferredClearanceM) 0.0 else config.clearanceWeight*config.stepM*(config.preferredClearanceM-max(0.0,spare))/config.preferredClearanceM
    }
    private fun primitive(from:Pose2,k:Double):List<TrajectoryPoint>? {
        val out=ArrayList<TrajectoryPoint>(); var travelled=0.0; var p=from
        while(travelled<config.stepM-1e-9) {
            val ds=min(config.sampleM,config.stepM-travelled); p=advance(p,k,ds); travelled+=ds
            if(!checker.free(p)) return null
            out.add(TrajectoryPoint(p,k,0.0))
        }
        return out
    }
    private fun rotation(from:Pose2,delta:Double):List<TrajectoryPoint>? {
        val steps=max(1,ceil(abs(delta)/0.05).toInt()); val out=ArrayList<TrajectoryPoint>()
        for(i in 1..steps) {
            val p=Pose2(from.x,from.y,wrapAngle(from.yaw+delta*i/steps))
            if(!checker.free(p)) return null
            out.add(TrajectoryPoint(p,0.0,0.0,inPlace=true))
        }
        return out
    }
    private fun analytic(from:Pose2,goal:Vec2,goalYaw:Double?):List<TrajectoryPoint>? {
        val bearing=atan2(goal.y-from.y,goal.x-from.x)
        // Free final heading: near the bearing first, then every 45 degrees (some goals only fit sideways).
        val yaws=if(goalYaw!=null) listOf(goalYaw) else (listOf(0.0,0.4,-0.4,0.8,-0.8).map { wrapAngle(bearing+it) }+(0 until 8).map { wrapAngle(it*PI/4) })
        return yaws.mapNotNull { yaw -> DubinsPath.shortest(from,Pose2(goal.x,goal.y,yaw),robot.minTurnRadiusM) }
            .sortedBy { it.length }
            .firstNotNullOfOrNull { path ->
                path.sample(from,config.sampleM).drop(1).takeIf { s -> s.all { checker.free(it.pose) } }
            }
    }
    private fun finish(nodes:List<Node>,index:Int,tail:List<TrajectoryPoint>?):PathPlan {
        val chain=ArrayList<Node>(); var i=index
        while(i>=0) { chain.add(nodes[i]); i=nodes[i].parent }
        chain.reverse()
        val raw=ArrayList<TrajectoryPoint>()
        chain.forEach { raw.addAll(it.samples) }
        if(tail!=null) raw.addAll(tail)
        val smooth=shortcut(raw)
        // Arc length along the ground; in-place samples add no distance.
        var s=0.0; val out=ArrayList<TrajectoryPoint>(smooth.size)
        smooth.forEachIndexed { k,p ->
            if(k>0) s+=p.pose.position.distance(smooth[k-1].pose.position)
            out.add(p.copy(s=s))
        }
        if(!out.all { checker.exactFree(it.pose) }) return PathPlan(emptyList(),"路径外廓复查失败")
        return PathPlan(out)
    }
    /** Replace wiggly primitive chains by single Dubins curves when collision-free. */
    private fun shortcut(raw:List<TrajectoryPoint>):List<TrajectoryPoint> {
        if(raw.size<3 || raw.any { it.inPlace }) return raw
        val stride=max(1,(config.stepM/config.sampleM).roundToInt())
        val anchors=(raw.indices step stride).toMutableList().also { if(it.last()!=raw.lastIndex) it.add(raw.lastIndex) }
        val out=mutableListOf(raw.first()); var a=0
        while(a<anchors.lastIndex) {
            var joined:List<TrajectoryPoint>?=null; var next=a+1
            for(jump in intArrayOf(anchors.lastIndex-a,64,32,16,8,4,2)) {
                val b=a+jump; if(jump<2 || b>anchors.lastIndex) continue
                val path=DubinsPath.shortest(raw[anchors[a]].pose,raw[anchors[b]].pose,robot.minTurnRadiusM) ?: continue
                val pts=path.sample(raw[anchors[a]].pose,config.sampleM).drop(1)
                val original=raw[anchors[b]].s-raw[anchors[a]].s+1e-9
                if(path.length<=original*1.05+config.stepM && pts.all { checker.free(it.pose) }) { joined=pts; next=b; break }
            }
            if(joined!=null) out.addAll(joined) else out.addAll(raw.subList(anchors[a]+1,anchors[a+1]+1))
            a=next
        }
        return out
    }
    /**
     * Obstacle-aware 2D shortest distance to the goal. Admissible: every footprint point keeps the margin,
     * and the rotation centre lies at least min(rear, half-width) inside the footprint, so the centre is
     * always at least that distance plus the margin from any obstacle.
     */
    private fun holonomicHeuristic(goal:Vec2):DoubleArray? {
        val n=field.width*field.height; val dist=DoubleArray(n) { Double.POSITIVE_INFINITY }
        val goalCell=field.cellOf(goal) ?: return null
        val threshold=min(robot.axleFromRearM,robot.halfWidth)+robot.marginM-field.res
        fun passable(id:Int)=field.raw(id)>threshold
        dist[goalCell]=0.0
        val queue=PriorityQueue<Int>(compareBy<Int> { dist[it] }.thenBy { it }); queue.add(goalCell)
        val res=field.res
        while(queue.isNotEmpty()) {
            val id=queue.poll(); val x=id%field.width; val y=id/field.width
            for(dy in -1..1) for(dx in -1..1) {
                if(dx==0 && dy==0) continue
                val nx=x+dx; val ny=y+dy
                if(nx !in 0 until field.width || ny !in 0 until field.height) continue
                val nid=ny*field.width+nx
                if(!passable(nid)) continue
                val c=dist[id]+res*(if(dx==0 || dy==0) 1.0 else sqrt(2.0))
                if(c<dist[nid]-1e-12) { dist[nid]=c; queue.add(nid) }
            }
        }
        return dist
    }
}
