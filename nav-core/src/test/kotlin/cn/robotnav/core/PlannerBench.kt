package cn.robotnav.core

import kotlin.math.PI

/** Planner timing on the simulation hall: java -cp ... cn.robotnav.core.PlannerBench */
object PlannerBench {
    @JvmStatic fun main(args:Array<String>) {
        val map=simHallMap()
        val robot=NavConfig().planningRobot
        val cases=listOf(
            "detour E" to Triple(Pose2(1.5,4.0,0.0),Vec2(8.5,4.0),null as Double?),
            "goal behind" to Triple(Pose2(3.0,1.4,0.0),Vec2(1.5,1.4),null),
            "heading PI" to Triple(Pose2(1.5,1.5,0.0),Vec2(2.5,6.5),PI),
            "sideways fit" to Triple(Pose2(1.5,4.0,0.0),Vec2(3.5,4.0),null),
            "far corner" to Triple(Pose2(1.5,1.5,0.0),Vec2(8.5,6.5),null))
        val config=PlannerConfig(budgetMs=60_000,maxExpansions=5_000_000)
        for(mode in DriveMode.values()) repeat(2) { round ->
            if(round==1) println("-- $mode")
            for((name,c) in cases) {
                val planner:PathPlanner=if(mode==DriveMode.HOLONOMIC) HolonomicPlanner(map,robot,config) else HybridPlanner(map,robot,config)
                val t0=System.nanoTime()
                val plan=planner.plan(c.first,c.second,c.third)
                val ms=(System.nanoTime()-t0)/1e6
                if(round==1) println("%-14s %8.1f ms  ok=%s  len=%.2f  expansions=%d  %s".format(name,ms,plan.success,plan.length,planner.lastExpansions,plan.error ?: ""))
            }
        }
    }
}
