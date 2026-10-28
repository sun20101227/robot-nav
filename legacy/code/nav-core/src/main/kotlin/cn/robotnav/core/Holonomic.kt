package cn.robotnav.core

import java.util.PriorityQueue
import kotlin.math.*

/** Mecanum (default): translate in any direction, turn on the spot. Differential: forward arcs only (fallback). */
enum class DriveMode { HOLONOMIC, DIFFERENTIAL }

interface PathPlanner {
    /** Search effort of the most recent plan() call (diagnostics and benchmarks). */
    val lastExpansions:Int
    fun plan(start:Pose2,goal:Vec2,goalYaw:Double?=null,cancelled:()->Boolean={false}):PathPlan
}

interface PathTracker {
    fun reset()
    fun update(pose:Pose2,trajectory:List<TrajectoryPoint>,dtS:Double,speedCapMps:Double,goalYaw:Double?=null):TrackOutput
}

/**
 * Planner for the mecanum base. The car keeps one travel heading while it translates, so the footprint test
 * is a 2D grid search per heading; heading changes happen only on the spot at the start and the goal, and
 * every turn is swept (checked every 0.05 rad). Candidate travel headings: the current one, the goal heading,
 * and quarter/half turns (a 700 x 600 outline sometimes fits a gap only one way round). The cheapest
 * candidate wins: path length plus turning, with turning priced by the swept envelope distance.
 */
class HolonomicPlanner(val map:MapData,val robot:RobotGeometry,val config:PlannerConfig=PlannerConfig(),
    val checker:FootprintChecker=FootprintChecker(map,robot)) : PathPlanner {
    private val field get()=checker.field
    override var lastExpansions=0; private set
    private class Candidate(val heading:Double,val turnStart:List<Pose2>,val turnEnd:List<Pose2>,val waypoints:List<Vec2>,val cost:Double)

    override fun plan(start:Pose2,goal:Vec2,goalYaw:Double?,cancelled:()->Boolean):PathPlan {
        if(!checker.exactFree(start)) return PathPlan(emptyList(),"起点处整车外廓不满足净空")
        if(goalYaw!=null) {
            require(goalYaw.isFinite())
            if(!checker.exactFree(Pose2(goal.x,goal.y,goalYaw))) return PathPlan(emptyList(),"目标朝向下整车外廓不满足净空")
        }
        val startCell=field.cellOf(start.position) ?: return PathPlan(emptyList(),"起点不在地图内")
        val goalCell=field.cellOf(goal) ?: return PathPlan(emptyList(),"目标不在可通行区域内")
        val deadline=System.nanoTime()+config.budgetMs*1_000_000
        lastExpansions=0
        val headings=(listOfNotNull(start.yaw,goalYaw)+listOf(start.yaw+PI/2,start.yaw-PI/2,start.yaw+PI))
            .map { wrapAngle(it) }.distinctBy { (mod2pi(it)*1000).roundToLong() }
        var best:Candidate?=null; var timedOut=false
        for(h in headings) {
            if(cancelled() || System.nanoTime()>deadline) { timedOut=true; break }
            if(!checker.exactFree(Pose2(goal.x,goal.y,h))) continue
            val turnStart=sweep(start.position,start.yaw,h) ?: continue
            val turnEnd=if(goalYaw==null) emptyList() else sweep(goal,h,goalYaw) ?: continue
            val cells=search(startCell,goalCell,goal,h,deadline,cancelled) ?: continue
            val waypoints=smooth(listOf(start.position)+cells.drop(1).dropLast(1).map { field.cellCentre(it) }+listOf(goal),h)
            val length=waypoints.zipWithNext { a,b -> a.distance(b) }.sum()
            val turning=(abs(wrapAngle(h-start.yaw))+(if(goalYaw==null) 0.0 else abs(wrapAngle(goalYaw-h))))*robot.envelopeRadiusM
            val cost=length+turning+(if(turnStart.isEmpty()) 0.0 else config.rotatePenalty)+(if(turnEnd.isEmpty()) 0.0 else config.rotatePenalty)
            if(best==null || cost<best.cost) best=Candidate(h,turnStart,turnEnd,waypoints,cost)
        }
        val chosen=best ?: return PathPlan(emptyList(),if(timedOut) "规划超时或已取消" else "无可行路径：障碍、边界或整车外廓阻断通行")
        val out=ArrayList<TrajectoryPoint>()
        out.add(TrajectoryPoint(start,0.0,0.0))
        chosen.turnStart.forEach { out.add(TrajectoryPoint(it,0.0,0.0,inPlace=true)) }
        var s=0.0
        for((a,b) in chosen.waypoints.zipWithNext()) {
            val d=a.distance(b); val n=max(1,ceil(d/config.sampleM).toInt())
            for(i in 1..n) {
                val p=Vec2(a.x+(b.x-a.x)*i/n,a.y+(b.y-a.y)*i/n)
                s+=d/n; out.add(TrajectoryPoint(Pose2(p.x,p.y,chosen.heading),0.0,s))
            }
        }
        chosen.turnEnd.forEach { out.add(TrajectoryPoint(it,0.0,s,inPlace=true)) }
        if(out.size<2) out.add(TrajectoryPoint(Pose2(goal.x,goal.y,chosen.heading),0.0,0.0))
        if(!out.all { checker.exactFree(it.pose) }) return PathPlan(emptyList(),"路径外廓复查失败")
        return PathPlan(out)
    }

    /** In-place turn samples from one heading to another (shorter way first), or null when either way is blocked. */
    private fun sweep(at:Vec2,from:Double,to:Double):List<Pose2>? {
        val short=wrapAngle(to-from)
        if(abs(short)<1e-6) return emptyList()
        for(delta in listOf(short,short-sign(short)*2*PI)) {
            val steps=max(1,ceil(abs(delta)/0.05).toInt())
            val poses=(1..steps).map { Pose2(at.x,at.y,wrapAngle(from+delta*it/steps)) }
            if(poses.all { checker.exactFree(it) }) return poses
        }
        return null
    }

    /** Weighted A* over grid cells for one fixed heading; cell cost grows near obstacles to keep paths centred. */
    private fun search(startCell:Int,goalCell:Int,goal:Vec2,heading:Double,deadline:Long,cancelled:()->Boolean):List<Int>? {
        val w=field.width; val n=w*field.height
        val penalty=DoubleArray(n) { Double.NaN }
        fun cost(id:Int):Double {
            val c=penalty[id]; if(!c.isNaN()) return c
            val p=field.cellCentre(id); val pose=Pose2(p.x,p.y,heading)
            val v=if(id!=startCell && id!=goalCell && !checker.free(pose)) Double.POSITIVE_INFINITY else {
                val spare=robot.coverCentres(pose).minOf { field.clearance(it) }-robot.coverRadius-robot.marginM
                if(spare>=config.preferredClearanceM) 0.0
                else config.clearanceWeight*(config.preferredClearanceM-max(0.0,spare))/config.preferredClearanceM
            }
            penalty[id]=v; return v
        }
        val g=DoubleArray(n) { Double.POSITIVE_INFINITY }; val parent=IntArray(n) { -1 }; val closed=BooleanArray(n)
        val open=PriorityQueue<Pair<Double,Int>>(compareBy<Pair<Double,Int>> { it.first }.thenBy { it.second })
        g[startCell]=0.0; open.add(config.heuristicWeight*field.cellCentre(startCell).distance(goal) to startCell)
        while(open.isNotEmpty()) {
            val id=open.poll().second
            if(closed[id]) continue
            closed[id]=true
            if(++lastExpansions>config.maxExpansions) return null
            if(lastExpansions%1024==0 && (System.nanoTime()>deadline || cancelled())) return null
            if(id==goalCell) {
                val cells=ArrayList<Int>(); var c=id
                while(c>=0) { cells.add(c); c=parent[c] }
                return cells.reversed()
            }
            val x=id%w; val y=id/w
            for(dy in -1..1) for(dx in -1..1) {
                if(dx==0 && dy==0) continue
                val nx=x+dx; val ny=y+dy
                if(nx !in 0 until w || ny !in 0 until field.height) continue
                val nid=ny*w+nx
                if(closed[nid]) continue
                val extra=cost(nid); if(extra.isInfinite()) continue
                val step=field.res*(if(dx==0 || dy==0) 1.0 else sqrt(2.0))
                val ng=g[id]+step*(1+extra)
                if(ng<g[nid]-1e-12) { g[nid]=ng; parent[nid]=id; open.add(ng+config.heuristicWeight*field.cellCentre(nid).distance(goal) to nid) }
            }
        }
        return null
    }

    /** Line-of-sight shortcutting: keep a waypoint only where the straight move at this heading would collide. */
    private fun smooth(points:List<Vec2>,heading:Double):List<Vec2> {
        if(points.size<=2) return points
        fun clear(a:Vec2,b:Vec2):Boolean {
            val n=max(1,ceil(a.distance(b)/config.sampleM).toInt())
            return (1 until n).all { i -> checker.free(Pose2(a.x+(b.x-a.x)*i/n,a.y+(b.y-a.y)*i/n,heading)) }
        }
        val out=mutableListOf(points.first()); var i=0
        while(i<points.lastIndex) {
            val candidates=listOf(points.lastIndex-i,64,32,16,8,4,2).map { i+it }.filter { it>i+1 && it<=points.lastIndex }
            val j=candidates.firstOrNull { clear(points[i],points[it]) } ?: (i+1)
            out.add(points[j]); i=j
        }
        return out
    }
}

/**
 * Path tracker for the mecanum base: moves straight toward a lookahead point on the path (any direction in the
 * body frame) while holding the planned heading, turns on the spot for in-place segments. Every command obeys
 * |(vx, vy)| + |w|*R <= maxEnvelopeSpeed and the external clearance cap, and slows smoothly into the goal.
 */
class HolonomicTracker(val robot:RobotGeometry,val config:TrackerConfig=TrackerConfig()) : PathTracker {
    private var progress=0
    private var speed=0.0
    private var path:List<TrajectoryPoint> = emptyList()
    override fun reset() { progress=0; speed=0.0; path=emptyList() }

    override fun update(pose:Pose2,trajectory:List<TrajectoryPoint>,dtS:Double,speedCapMps:Double,goalYaw:Double?):TrackOutput {
        if(trajectory.size<2 || !dtS.isFinite() || dtS<=0 || dtS>0.2 || !speedCapMps.isFinite()) { speed=0.0; return TrackOutput(MotionCommand.STOP,fault="跟踪输入无效") }
        if(trajectory!==path) { path=trajectory; progress=0; speed=0.0 }
        // Rotation samples share one position: the nearest-point search never runs into an in-place turn;
        // only the turn logic below advances past it, once the heading is reached.
        var end=min(path.size,progress+80)
        for(k in progress+1 until end) if(path[k].inPlace) { end=k; break }
        var bestIndex=progress; var bestDistance=Double.POSITIVE_INFINITY
        for(i in progress until end) {
            val d=pose.position.distance(path[i].pose.position)
            if(d<bestDistance-1e-12) { bestDistance=d; bestIndex=i }
        }
        progress=bestIndex
        if(bestDistance>config.maxCrossTrackM) return stop("偏离路径 %.2f m".format(bestDistance))
        val last=path.last()
        val toGoal=pose.position.distance(last.pose.position)
        val finalYaw=goalYaw ?: last.pose.yaw
        val atEnd=progress>=path.lastIndex-1 || path.subList(progress+1,path.size).all { it.inPlace } ||
            (toGoal<=config.goalToleranceM && last.s-path[progress].s<=config.goalToleranceM*2)
        if(atEnd && toGoal<=config.goalToleranceM) {
            val err=wrapAngle(finalYaw-pose.yaw)
            if(abs(err)<=config.goalYawToleranceRad) { speed=0.0; return TrackOutput(MotionCommand.STOP,arrived=true) }
            return rotate(err)
        }
        val next=path[min(progress+1,path.lastIndex)]
        if(next.inPlace) {
            var j=progress+1
            while(j<path.lastIndex && path[j+1].inPlace) j++
            val err=wrapAngle(path[j].pose.yaw-pose.yaw)
            if(abs(err)<=0.03) { progress=j; return TrackOutput(MotionCommand.STOP) }
            return rotate(err)
        }
        val lookahead=(speed*config.lookaheadTimeS).coerceIn(config.minLookaheadM,config.maxLookaheadM)
        val target=path.subList(progress,path.size).firstOrNull { !it.inPlace && it.pose.position.distance(pose.position)>=lookahead }
            ?: path.last { !it.inPlace }
        val dx=target.pose.x-pose.x; val dy=target.pose.y-pose.y; val dist=hypot(dx,dy)
        val yawErr=wrapAngle(target.pose.yaw-pose.yaw)
        val w=(1.5*yawErr).coerceIn(-robot.maxInPlaceYawRate*0.5,robot.maxInPlaceYawRate*0.5)
        val remaining=max(0.0,last.s-path[progress].s)+bestDistance
        val vApproach=sqrt(2*config.maxDecelMps2*max(0.0,remaining-config.goalToleranceM*0.5))
        val vEnvelope=max(0.0,robot.maxEnvelopeSpeedMps-abs(w)*robot.envelopeRadiusM)
        val desired=minOf(vEnvelope,vApproach,max(0.0,speedCapMps),if(dist<1e-6) 0.0 else Double.POSITIVE_INFINITY)
        speed=if(desired>speed) min(desired,speed+config.maxAccelMps2*dtS) else desired
        if(dist<1e-6) return TrackOutput(bounded(0.0,0.0,w))
        val wx=dx/dist*speed; val wy=dy/dist*speed
        val c=cos(pose.yaw); val s=sin(pose.yaw)
        return TrackOutput(bounded(c*wx+s*wy,-s*wx+c*wy,w))
    }

    private fun rotate(err:Double):TrackOutput {
        speed=0.0
        return TrackOutput(bounded(0.0,0.0,sign(err)*min(robot.maxInPlaceYawRate,1.2*abs(err))))
    }
    private fun stop(reason:String):TrackOutput { speed=0.0; return TrackOutput(MotionCommand.STOP,fault=reason) }
    /** Final guard: scale to the envelope limit (never trust upstream arithmetic). */
    private fun bounded(vx:Double,vy:Double,w:Double):MotionCommand {
        val e=robot.envelopeSpeed(vx,w,vy)
        val k=if(e>robot.maxEnvelopeSpeedMps) robot.maxEnvelopeSpeedMps/e else 1.0
        return MotionCommand(vx*k,w*k,vy*k)
    }
}
