package cn.robotnav.core

import kotlin.math.hypot

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.io.File
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

/** Dependency-light executable suite: tools/test-core.ps1 invokes CoreChecksKt. */
internal class Checks {
    private var count = 0
    private val failures = mutableListOf<String>()

    fun test(name: String, body: () -> Unit) {
        count++
        try {
            body()
            println("PASS $name")
        } catch (failure: Throwable) {
            if (failure is VirtualMachineError || failure is ThreadDeath) throw failure
            val detail = "$name: ${failure.javaClass.simpleName}: ${failure.message ?: "no message"}"
            failures.add(detail)
            System.err.println("FAIL $detail")
        }
    }

    fun finish() {
        println("\nCore checks: $count total, ${count - failures.size} passed, ${failures.size} failed")
        if (failures.isNotEmpty()) {
            System.err.println("Failure summary:")
            failures.forEachIndexed { index, failure -> System.err.println("  ${index + 1}. $failure") }
        }
        check(failures.isEmpty()) { "${failures.size} of $count core checks failed (see named failures above)" }
    }
}

internal fun near(actual: Double, expected: Double, label: String, tolerance: Double = 1e-9) {
    check(actual.isFinite() && abs(actual - expected) <= tolerance) {
        "$label: expected $expected +/- $tolerance, got $actual"
    }
}

internal fun stopped(command: MotionCommand, label: String = "command") {
    check(command == MotionCommand.STOP) { "$label: expected STOP, got $command" }
}

internal fun rejects(label: String, body: () -> Unit) {
    try {
        body()
    } catch (_: IllegalArgumentException) {
        return
    } catch (_: IllegalStateException) {
        return
    } catch (_: com.google.gson.JsonParseException) {
        return
    }
    error("$label: invalid input was accepted")
}

internal fun rectangle(x0: Double, y0: Double, x1: Double, y1: Double) =
    listOf(Vec2(x0, y0), Vec2(x1, y0), Vec2(x1, y1), Vec2(x0, y1))

private fun fixtureMap(
    boundary: List<Vec2> = rectangle(0.0, 0.0, 4.0, 4.0),
    obstacles: List<List<Vec2>> = emptyList(),
    resolution: Double = 0.1
) = MapData(1, "checks-map", "checks-calibration", true, resolution, boundary, obstacles,
    VehicleConfig(0.1, 0.05, 0.15, 0.3, 0.1), emptyList())

// Independent input fixture: decode tests do not rely on encode to produce their starting JSON.
private const val MAP_JSON = """{
  "version":1,"mapId":"checks-map","calibrationId":"checks-calibration","simulationOnly":true,
  "resolutionM":0.1,"boundary":[[0,0],[4,0],[4,4],[0,4]],"obstacles":[],
  "vehicle":{"radiusM":0.1,"safetyMarginM":0.05,"maxSpeedMps":0.15,
             "maxYawRateRadps":0.3,"maxAccelMps2":0.1},"tags":[]
}"""
private const val TAG_JSON = """{"id":7,"sizeM":0.2,"x":1,"y":2,"z":0.8,"roll":0,"pitch":0,"yaw":0.3}"""

private fun changedJson(change: (JsonObject) -> Unit): String =
    JsonParser.parseString(MAP_JSON).asJsonObject.apply(change).toString()

private fun JsonObject.raw(name: String, json: String) { add(name, JsonParser.parseString(json)) }

private fun geometryChecks(c: Checks) {
    c.test("Geometry / right-handed rotated composition") {
        val pose = Pose2(2.0, 3.0, PI / 2).compose(Pose2(1.0, 0.0, PI / 2))
        near(pose.x, 2.0, "x"); near(pose.y, 4.0, "y"); near(pose.yaw, -PI, "yaw")
    }
    c.test("Geometry / composition is ordered, not commutative") {
        val a = Pose2(2.0, -1.0, PI / 2)
        val b = Pose2(1.0, 0.0, 0.0)
        check(a.compose(b).position != b.compose(a).position) { "Transform order was lost" }
        near(a.compose(b).y, 0.0, "parent rotation applied to child")
    }
    c.test("Geometry / left and right inverse and roundtrip") {
        val a = Pose2(2.1, -3.4, 0.73)
        for (identity in listOf(a.compose(a.inverse()), a.inverse().compose(a))) {
            near(identity.x, 0.0, "identity x"); near(identity.y, 0.0, "identity y")
            near(identity.yaw, 0.0, "identity yaw")
        }
        val child = Pose2(-1.3, 0.9, -2.0)
        val recovered = a.inverse().compose(a.compose(child))
        near(recovered.x, child.x, "roundtrip x"); near(recovered.y, child.y, "roundtrip y")
        near(recovered.yaw, child.yaw, "roundtrip yaw")
    }
    for ((input, expected) in listOf(0.0 to 0.0, PI to -PI, -PI to -PI,
        3 * PI to -PI, -3 * PI to -PI, 2 * PI + 0.2 to 0.2, -2 * PI - 0.2 to -0.2)) {
        c.test("Geometry / wrapAngle($input)") { near(wrapAngle(input), expected, "wrapped angle") }
    }
    c.test("Geometry / distance and degenerate segment") {
        near(Vec2(1.0, 2.0).distance(Vec2(4.0, 6.0)), 5.0, "Euclidean distance")
        near(pointSegmentDistance(Vec2(3.0, 4.0), Vec2(0.0, 0.0), Vec2(0.0, 0.0)), 5.0, "point segment")
        near(segmentDistance(Vec2(0.0, 0.0), Vec2(2.0, 0.0), Vec2(1.0, -1.0), Vec2(1.0, 1.0)), 0.0, "crossing segments")
    }
    for (value in listOf(Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY)) {
        val cases: List<Pair<String, () -> Unit>> = listOf(
            "Vec2.x" to { Vec2(value, 0.0); Unit }, "Vec2.y" to { Vec2(0.0, value); Unit },
            "Pose2.x" to { Pose2(value, 0.0, 0.0); Unit }, "Pose2.y" to { Pose2(0.0, value, 0.0); Unit },
            "Pose2.yaw" to { Pose2(0.0, 0.0, value); Unit }, "wrapAngle" to { wrapAngle(value); Unit },
            "MotionCommand.linear" to { MotionCommand(value, 0.0); Unit },
            "MotionCommand.angular" to { MotionCommand(0.0, value); Unit })
        for ((name, make) in cases) c.test("Geometry / rejects $name=$value") { rejects(name, make) }
    }
}

private fun mapChecks(c: Checks) {
    c.test("MapCodec / independent fixture and roundtrip") {
        check(MapCodec.decode(MAP_JSON) == fixtureMap()) { "Decoded fixture differs from explicit model" }
        check(MapCodec.decode(MapCodec.encode(fixtureMap())) == fixtureMap()) { "Map roundtrip changed values" }
    }
    c.test("MapCodec / demo-map exact values and roundtrip") {
        val file = File("config/demo-map.json")
        check(file.isFile) { "Missing ${file.absolutePath}; run from project root via tools/test-core.ps1" }
        val map = MapCodec.decode(file.readText(Charsets.UTF_8))
        check(map.mapId == "SIMULATION-6x5-v1" && map.calibrationId == "SIMULATION-NOT-CALIBRATED")
        check(map.simulationOnly && map.tags.isEmpty() && map.obstacles.size == 1)
        near(map.resolutionM, 0.05, "demo resolution"); near(map.vehicle.clearanceM, 0.45, "full clearance")
        check(MapCodec.decode(MapCodec.encode(map)) == map) { "Demo map roundtrip changed values" }
    }
    c.test("MapCodec / real tagged map roundtrip") {
        val map = MapCodec.decode(changedJson { it.raw("simulationOnly", "false"); it.raw("tags", "[$TAG_JSON]") })
        check(!map.simulationOnly && map.tags.single().id == 7)
        check(MapCodec.decode(MapCodec.encode(map)) == map) { "Tag transform fields lost" }
    }
    for (field in listOf("version", "mapId", "calibrationId", "simulationOnly", "resolutionM", "boundary", "obstacles", "vehicle", "tags")) {
        c.test("MapCodec / missing $field") { rejects(field) { MapCodec.decode(changedJson { it.remove(field) }) } }
        c.test("MapCodec / null $field") { rejects(field) { MapCodec.decode(changedJson { it.raw(field, "null") }) } }
    }
    val wrongTypes = listOf(
        "version" to "\"1\"", "version" to "true", "version" to "1.5", "version" to "2147483648",
        "mapId" to "12", "mapId" to "false", "calibrationId" to "12",
        "simulationOnly" to "\"true\"", "simulationOnly" to "1",
        "resolutionM" to "\"0.1\"", "resolutionM" to "false", "resolutionM" to "1e999",
        "boundary" to "{}", "obstacles" to "{}", "vehicle" to "[]", "tags" to "{}")
    for ((field, value) in wrongTypes) c.test("MapCodec / strict $field=$value") {
        rejects(field) { MapCodec.decode(changedJson { it.raw(field, value) }) }
    }
    for (field in listOf("radiusM", "safetyMarginM", "maxSpeedMps", "maxYawRateRadps", "maxAccelMps2")) {
        for (value in listOf("\"0.1\"", "true", "null", "1e999", "-0.1")) {
            c.test("MapCodec / strict vehicle.$field=$value") {
                rejects(field) { MapCodec.decode(changedJson { it.getAsJsonObject("vehicle").raw(field, value) }) }
            }
        }
    }
    for (field in listOf("id", "sizeM", "x", "y", "z", "roll", "pitch", "yaw")) {
        c.test("MapCodec / strict tag.$field numeric string") {
            val tag = JsonParser.parseString(TAG_JSON).asJsonObject.apply { raw(field, "\"1\"") }
            rejects(field) { MapCodec.decode(changedJson { it.raw("tags", "[$tag]") }) }
        }
    }
    val malformedPolygons = listOf(
        "empty" to "[]", "two vertices" to "[[0,0],[4,4]]", "short point" to "[[0],[4,0],[0,4]]",
        "long point" to "[[0,0,0],[4,0],[0,4]]", "string coordinate" to "[[\"0\",0],[4,0],[0,4]]",
        "nonfinite coordinate" to "[[1e999,0],[4,0],[0,4]]", "null point" to "[null,[4,0],[0,4]]",
        "repeated adjacent" to "[[0,0],[4,0],[4,0],[0,4]]", "repeated closing" to "[[0,0],[4,0],[0,4],[0,0]]",
        "collinear" to "[[0,0],[1,1],[2,2]]", "self crossing" to "[[0,0],[3,3],[0,3],[2,0]]",
        "out of bounds" to "[[0,0],[1001,0],[0,4]]")
    for ((name, polygon) in malformedPolygons) c.test("MapCodec / malformed polygon $name") {
        rejects(name) { MapCodec.decode(changedJson { it.raw("boundary", polygon) }) }
    }
    c.test("MapCodec / polygon vertex limit 256 accepted, 257 rejected") {
        fun polygon(n: Int) = (0 until n).map { i ->
            val angle = i * 2 * PI / n
            Vec2(2.0 + cos(angle), 2.0 + sin(angle))
        }
        check(MapCodec.decode(MapCodec.encode(fixtureMap(boundary = polygon(256)))).boundary.size == 256)
        rejects("257 vertices") { fixtureMap(boundary = polygon(257)) }
    }
    for ((name, field, value) in listOf(
        Triple("wrong version", "version", "2"), Triple("blank map", "mapId", "\" \""),
        Triple("blank calibration", "calibrationId", "\"\""),
        Triple("too fine", "resolutionM", "0.019999"), Triple("too coarse", "resolutionM", "0.200001"),
        Triple("real without tags", "simulationOnly", "false"),
        Triple("duplicate tag IDs", "tags", "[$TAG_JSON,$TAG_JSON]"),
        Triple("outside obstacle", "obstacles", "[[[3,3],[5,3],[3,4]]]"),
        Triple("malformed obstacle", "obstacles", "[[[1,1],[2,2],[3,3]]]"))) {
        c.test("MapCodec / $name") { rejects(name) { MapCodec.decode(changedJson { it.raw(field, value) }) } }
    }
    c.test("MapCodec / IDs at 80 characters accepted, 81 rejected") {
        val map = fixtureMap().copy(mapId = "m".repeat(80), calibrationId = "c".repeat(80))
        check(MapCodec.decode(MapCodec.encode(map)) == map)
        rejects("long mapId") { map.copy(mapId = "m".repeat(81)) }
        rejects("long calibrationId") { map.copy(calibrationId = "c".repeat(81)) }
    }
    c.test("MapCodec / resolution endpoints accepted") {
        for (resolution in listOf(0.02, 0.2)) {
            val map = fixtureMap(resolution = resolution)
            check(MapCodec.decode(MapCodec.encode(map)).resolutionM == resolution)
        }
    }
    c.test("MapCodec / grid exactly 250000 cells accepted") {
        val map = fixtureMap(boundary = rectangle(0.0, 0.0, 10.0, 10.0), resolution = 0.02)
        val decoded = MapCodec.decode(MapCodec.encode(map))
        check(GridMap(decoded).width * GridMap(decoded).height == 250000) { "Wrong grid dimensions" }
    }
    c.test("MapCodec / grid ceiling exceeds 250000 cells") {
        rejects("oversized grid") { MapCodec.decode(changedJson {
            it.raw("resolutionM", "0.02"); it.raw("boundary", "[[0,0],[10.0001,0],[10.0001,10],[0,10]]")
        }) }
    }
    c.test("MapCodec / obstacle limit 128 accepted, 129 rejected") {
        val obstacle = rectangle(1.0, 1.0, 1.1, 1.1)
        val map = fixtureMap(obstacles = List(128) { obstacle })
        check(MapCodec.decode(MapCodec.encode(map)).obstacles.size == 128)
        rejects("129 obstacles") { map.copy(obstacles = List(129) { obstacle }) }
    }
    for ((name, text) in listOf("truncated" to "{\"version\":", "array root" to "[]",
        "null root" to "null", "oversized text" to " ".repeat(1_000_001))) {
        c.test("MapCodec / malformed document $name") { rejects(name) { MapCodec.decode(text) } }
    }
}

private fun validPlan(plan: PlanResult, grid: GridMap, start: Vec2, goal: Vec2) {
    check(plan.success) { "Expected route, got ${plan.error}" }
    check(plan.path.first() == start && plan.path.last() == goal) { "Planner changed exact endpoints: ${plan.path}" }
    plan.path.forEachIndexed { index, point -> check(grid.isPointFree(point)) { "Blocked waypoint $index: $point" } }
    plan.path.zipWithNext().forEachIndexed { index, (a, b) ->
        check(grid.isSegmentFree(a, b)) { "Unsafe segment $index: $a -> $b" }
    }
}

private fun plannerChecks(c: Checks) {
    c.test("Planner / open route preserves exact non-grid endpoints") {
        val grid = GridMap(fixtureMap()); val start = Vec2(0.413, 0.527); val goal = Vec2(3.123, 3.231)
        val plan = AStarPlanner(grid).plan(start, goal)
        validPlan(plan, grid, start, goal)
        check(plan.path.size == 2) { "Unnecessary detour in open space" }
    }
    c.test("Planner / identical free start and goal") {
        val grid = GridMap(fixtureMap()); val point = Vec2(0.7, 0.9)
        validPlan(AStarPlanner(grid).plan(point, point), grid, point, point)
    }
    val obstructed = fixtureMap(obstacles = listOf(rectangle(1.7, 1.0, 2.3, 3.0)))
    for ((name, start, goal) in listOf(
        Triple("blocked start", Vec2(2.0, 2.0), Vec2(3.5, 2.0)),
        Triple("blocked goal", Vec2(0.5, 2.0), Vec2(2.0, 2.0)),
        Triple("outside start", Vec2(-0.1, 2.0), Vec2(3.5, 2.0)),
        Triple("outside goal", Vec2(0.5, 2.0), Vec2(4.1, 2.0)),
        Triple("boundary clearance", Vec2(0.15, 2.0), Vec2(3.5, 2.0)))) {
        c.test("Planner / $name rejected") {
            val plan = AStarPlanner(GridMap(obstructed)).plan(start, goal)
            check(!plan.success && plan.path.isEmpty() && !plan.error.isNullOrBlank()) { "Unsafe route accepted: $plan" }
        }
    }
    c.test("Planner / boundary and obstacle exact clearance is blocked") {
        val grid = GridMap(fixtureMap(obstacles = listOf(rectangle(1.0, 1.0, 2.0, 2.0))))
        val clearance = grid.data.vehicle.clearanceM
        check(!grid.isPointFree(Vec2(clearance, 3.0))) { "Boundary tangent accepted" }
        check(grid.isPointFree(Vec2(clearance + 1e-6, 3.0))) { "Safe boundary clearance rejected" }
        check(!grid.isPointFree(Vec2(1.5, 2.0 + clearance))) { "Obstacle tangent accepted" }
        check(grid.isPointFree(Vec2(1.5, 2.0 + clearance + 1e-6)))
        check(!grid.isSegmentFree(Vec2(0.5, 2.0 + clearance), Vec2(2.5, 2.0 + clearance))) { "Tangent segment accepted" }
        check(grid.isSegmentFree(Vec2(0.5, 2.0 + clearance + 1e-6), Vec2(2.5, 2.0 + clearance + 1e-6)))
    }
    c.test("Planner / exact segment catches thin off-grid obstacle") {
        val grid = GridMap(fixtureMap(obstacles = listOf(rectangle(1.011, 1.999, 1.013, 2.001))))
        val a = Vec2(0.5, 2.0); val b = Vec2(3.5, 2.0)
        check(grid.isPointFree(a) && grid.isPointFree(b))
        check(!grid.isSegmentFree(a, b)) { "Thin obstacle was skipped between samples" }
        validPlan(AStarPlanner(grid).plan(a, b), grid, a, b)
    }
    c.test("Planner / exact segment cannot leave concave boundary") {
        val boundary = listOf(Vec2(0.0, 0.0), Vec2(4.0, 0.0), Vec2(4.0, 4.0),
            Vec2(3.0, 4.0), Vec2(3.0, 1.0), Vec2(1.0, 1.0), Vec2(1.0, 4.0), Vec2(0.0, 4.0))
        val grid = GridMap(fixtureMap(boundary = boundary)); val a = Vec2(0.5, 3.0); val b = Vec2(3.5, 3.0)
        check(grid.isPointFree(a) && grid.isPointFree(b))
        check(!grid.isSegmentFree(a, b)) { "Shortcut through exterior accepted" }
        validPlan(AStarPlanner(grid).plan(a, b), grid, a, b)
    }
    c.test("Planner / wall detour is clear, simplified, and deterministic") {
        val grid = GridMap(obstructed); val planner = AStarPlanner(grid)
        val a = Vec2(0.5, 2.0); val b = Vec2(3.5, 2.0); val plan = planner.plan(a, b)
        validPlan(plan, grid, a, b)
        check(plan.path.size > 2) { "Wall-crossing direct route accepted" }
        check(plan.path.any { it.y < 0.85 || it.y > 3.15 }) { "Route did not detour around inflated wall" }
        check(planner.plan(a, b).path == plan.path) { "Planning is not deterministic" }
        validPlan(planner.plan(b, a), grid, b, a)
    }
    c.test("Planner / full-height barrier is unreachable") {
        val grid = GridMap(fixtureMap(obstacles = listOf(rectangle(1.9, 0.0, 2.1, 4.0))))
        val a = Vec2(0.5, 2.0); val b = Vec2(3.5, 2.0)
        check(grid.isPointFree(a) && grid.isPointFree(b))
        val plan = AStarPlanner(grid).plan(a, b)
        check(!plan.success && plan.path.isEmpty() && !plan.error.isNullOrBlank()) { "Barrier crossed: $plan" }
    }
    c.test("Planner / narrow gap is closed by full vehicle clearance") {
        val grid = GridMap(fixtureMap(obstacles = listOf(
            rectangle(1.9, 0.0, 2.1, 1.86), rectangle(1.9, 2.14, 2.1, 4.0))))
        check(!grid.isPointFree(Vec2(2.0, 2.0))) { "0.28m gap fits a 0.30m clearance diameter" }
        check(!AStarPlanner(grid).plan(Vec2(0.5, 2.0), Vec2(3.5, 2.0)).success)
    }
    c.test("Planner / grid indexing and out-of-range cells") {
        val grid = GridMap(fixtureMap(boundary = rectangle(-2.0, -1.0, 2.0, 3.0)))
        check(grid.width == 40 && grid.height == 40)
        check(grid.cell(grid.center(3, 7)) == (3 to 7))
        for ((x, y) in listOf(-1 to 0, 0 to -1, 40 to 0, 0 to 40)) check(!grid.freeCell(x, y)) { "Cell ($x,$y) accepted" }
    }
}

private fun followerChecks(c: Checks) {
    val vehicle = fixtureMap().vehicle
    val straight = listOf(Vec2(0.0, 0.0), Vec2(2.0, 0.0))
    val origin = Pose2(0.0, 0.0, 0.0)
    for (dt in listOf(-1.0, 0.0, 0.200001, Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY)) {
        c.test("PathFollower / dt=$dt stops and clears accumulated speed") {
            val follower = PathFollower(vehicle)
            repeat(10) { follower.update(origin, straight, 0.1) }
            stopped(follower.update(origin, straight, dt))
            near(follower.update(origin, straight, 0.1).linearMps, 0.01, "restart acceleration")
        }
    }
    for (path in listOf(emptyList(), listOf(Vec2(2.0, 0.0)))) {
        c.test("PathFollower / ${path.size}-point path stops") {
            val follower = PathFollower(vehicle)
            follower.update(origin, straight, 0.1)
            stopped(follower.update(origin, path, 0.1))
            near(follower.update(origin, straight, 0.1).linearMps, 0.01, "reset after invalid path")
        }
    }
    c.test("PathFollower / dt=0.2 accepted and acceleration bounded") {
        val follower = PathFollower(vehicle)
        var previous = 0.0
        repeat(20) {
            val command = follower.update(origin, straight, 0.2)
            check(command.linearMps >= previous && command.linearMps - previous <= 0.020000001) { "Acceleration jump: $previous -> $command" }
            check(command.linearMps <= vehicle.maxSpeedMps)
            near(command.angularRadps, 0.0, "straight yaw")
            previous = command.linearMps
        }
        near(previous, vehicle.maxSpeedMps, "speed reaches maximum")
    }
    c.test("PathFollower / arrival includes exact 0.08m boundary") {
        val path = listOf(Vec2(-2.0, 0.0), Vec2(0.0, 0.0))
        for (x in listOf(-0.08, -0.079999, 0.0)) {
            val follower = PathFollower(vehicle)
            follower.update(Pose2(-1.0, 0.0, 0.0), path, 0.1)
            stopped(follower.update(Pose2(x, 0.0, 0.0), path, 0.1), "arrival at x=$x")
        }
        check(PathFollower(vehicle).update(Pose2(-0.080001, 0.0, 0.0), path, 0.1).linearMps > 0.0)
    }
    c.test("PathFollower / stop before ninety-degree turn, then reaccelerate") {
        val follower = PathFollower(vehicle)
        val path = listOf(Vec2(0.0, 0.0), Vec2(1.0, 0.0), Vec2(1.0, 1.0))
        repeat(10) { follower.update(origin, path, 0.1) }
        val turn = follower.update(Pose2(1.0, 0.0, 0.0), path, 0.1)
        near(turn.linearMps, 0.0, "turn must stop immediately")
        near(turn.angularRadps, vehicle.maxYawRateRadps, "left turn saturation")
        near(follower.update(Pose2(1.0, 0.0, PI / 2), path, 0.1).linearMps, 0.01, "acceleration after turn")
    }
    c.test("PathFollower / heading threshold and right-turn sign") {
        check(PathFollower(vehicle).update(Pose2(0.0, 0.0, -0.119999), straight, 0.1).linearMps > 0.0)
        val beyond = PathFollower(vehicle).update(Pose2(0.0, 0.0, -0.120001), straight, 0.1)
        near(beyond.linearMps, 0.0, "heading error just over threshold")
        val right = PathFollower(vehicle).update(Pose2(0.0, 0.0, PI / 2), straight, 0.1)
        near(right.linearMps, 0.0, "right turn stop"); near(right.angularRadps, -0.3, "right turn sign")
    }
    for ((radius, yaw) in listOf(0.35 to -0.1, 2.0 to -PI / 2, 2.0 to PI / 2)) {
        c.test("PathFollower / outer-envelope speed bound radius=$radius yaw=$yaw") {
            val config = vehicle.copy(radiusM = radius)
            val follower = PathFollower(config)
            repeat(30) {
                val command = follower.update(Pose2(0.0, 0.0, yaw), straight, 0.1)
                val envelopeSpeed = command.linearMps + abs(command.angularRadps) * config.radiusM
                check(envelopeSpeed <= config.maxSpeedMps + 1e-9) {
                    "Vehicle envelope speed $envelopeSpeed exceeds ${config.maxSpeedMps}: $command, radius=$radius"
                }
            }
        }
    }
    c.test("PathFollower / changed path and explicit reset clear speed") {
        val follower = PathFollower(vehicle)
        repeat(10) { follower.update(origin, straight, 0.1) }
        val changed = listOf(Vec2(0.0, 0.0), Vec2(3.0, 0.0))
        near(follower.update(origin, changed, 0.1).linearMps, 0.01, "new path starts slowly")
        follower.update(origin, changed, 0.1); follower.reset()
        near(follower.update(origin, changed, 0.1).linearMps, 0.01, "explicit reset starts slowly")
    }
}

private fun observation(
    sequence: Long = 0, capturedMs: Long = 1000, session: Long = 1, pose: Pose2 = Pose2(0.0, 0.0, 0.0)
) = PoseObservation(session, sequence, capturedMs, "checks-map", "checks-calibration", pose, 1.0, 60.0, 1, true)

private fun localizationChecks(c: Checks) {
    fun gate() = LocalizationGate(fixtureMap()).apply { resetSession(1) }
    c.test("LocalizationGate / startup cannot accept before explicit session") {
        val g = LocalizationGate(fixtureMap())
        check(g.current(1000) == null && g.rejection != null)
        check(!g.accept(observation(session = 0), 1000)) { "Uninitialized session accepted" }
        check(!g.accept(observation(), 1000)) { "Implicit session accepted" }
        g.resetSession(1)
        check(g.accept(observation(), 1000) && g.rejection == null)
    }
    for (session in listOf(0L, -1L)) c.test("LocalizationGate / reset rejects session $session") {
        rejects("session") { gate().resetSession(session) }
    }
    for (age in listOf(149L, 150L)) c.test("LocalizationGate / accept age ${age}ms") {
        val g = gate(); val accepted = g.accept(observation(), 1000 + age)
        check(accepted == (age < 150)) { "Age $age acceptance=$accepted" }
        check((g.current(1000 + age) != null) == accepted)
    }
    c.test("LocalizationGate / current valid at 149ms, expired at 150ms") {
        val g = gate(); check(g.accept(observation(), 1000))
        check(g.current(1149) == observation().pose)
        check(g.current(1150) == null && g.rejection != null) { "150ms sample still usable" }
    }
    c.test("LocalizationGate / expired observation cannot resurrect after clock rollback [regression]") {
        val g = gate(); check(g.accept(observation(capturedMs = 1000), 1000))
        check(g.current(1150) == null) { "Observation must expire at 150ms" }
        check(g.current(1100) == null) { "Expired sample captured at 1000 resurrected after current(1150), current(1100)" }
    }
    c.test("LocalizationGate / current before capture is untrusted") {
        val g = gate(); check(g.accept(observation(), 1000))
        check(g.current(999) == null && g.rejection != null)
    }
    val invalid: List<Pair<String, PoseObservation>> = listOf(
        "wrong session" to observation(session = 2), "negative sequence" to observation(sequence = -1),
        "future capture" to observation(capturedMs = 1001), "negative capture" to observation(capturedMs = -1),
        "map mismatch" to observation().copy(mapId = "other"),
        "calibration mismatch" to observation().copy(calibrationId = "other"),
        "invalid flag" to observation().copy(valid = false),
        "negative error" to observation().copy(reprojectionErrorPx = -0.000001),
        "error above 2px" to observation().copy(reprojectionErrorPx = 2.000001),
        "NaN error" to observation().copy(reprojectionErrorPx = Double.NaN),
        "infinite error" to observation().copy(reprojectionErrorPx = Double.POSITIVE_INFINITY),
        "tag below 30px" to observation().copy(tagPixels = 29.999999),
        "NaN pixels" to observation().copy(tagPixels = Double.NaN),
        "infinite pixels" to observation().copy(tagPixels = Double.POSITIVE_INFINITY),
        "zero tags" to observation().copy(tagCount = 0), "negative tags" to observation().copy(tagCount = -1))
    for ((name, sample) in invalid) c.test("LocalizationGate / rejects $name and clears previous pose") {
        val g = gate(); check(g.accept(observation(sequence = 0, capturedMs = 990), 990))
        val candidate = if (sample.sequence < 0) sample else sample.copy(sequence = 1)
        check(!g.accept(candidate, 1000)) { "$name accepted" }
        check(g.current(1000) == null && !g.rejection.isNullOrBlank()) { "Rejected sample left previous pose trusted" }
    }
    c.test("LocalizationGate / negative now rejected") {
        val g = gate(); check(!g.accept(observation(capturedMs = 0), -1)); check(g.current(0) == null)
    }
    for (error in listOf(0.0, 2.0)) c.test("LocalizationGate / quality inclusive error=$error pixels=30 count=1") {
        val g = gate()
        check(g.accept(observation().copy(reprojectionErrorPx = error, tagPixels = 30.0), 1000)) { g.rejection ?: "rejected" }
    }
    c.test("LocalizationGate / duplicate and out-of-order sequence rejected") {
        for (sequence in listOf(9L, 10L)) {
            val g = gate(); check(g.accept(observation(sequence = 10), 1000))
            check(!g.accept(observation(sequence = sequence, capturedMs = 1010), 1010)) { "Sequence $sequence accepted after 10" }
            check(g.current(1010) == null)
        }
    }
    c.test("LocalizationGate / poison frame consumes sequence") {
        val g = gate()
        check(!g.accept(observation(sequence = 5).copy(valid = false), 1000))
        check(!g.accept(observation(sequence = 5), 1000)) { "Rejected sequence retried successfully" }
        check(g.accept(observation(sequence = 6, capturedMs = 1010), 1010))
    }
    c.test("LocalizationGate / reset drops old pose and sequence") {
        val g = gate(); check(g.accept(observation(sequence = 100), 1000)); g.resetSession(2)
        check(g.current(1000) == null && g.rejection != null)
        check(!g.accept(observation(sequence = 101), 1000))
        check(g.accept(observation(sequence = 0, session = 2), 1000))
    }
    for (timestamp in listOf(999L, 1000L)) c.test("LocalizationGate / capture timestamp $timestamp cannot follow 1000") {
        val g = gate(); check(g.accept(observation(), 1000))
        check(!g.accept(observation(sequence = 1, capturedMs = timestamp), 1010)) { "Old image accepted with new sequence" }
    }
    for ((distance, accepted) in listOf(0.08 to true, 0.080001 to false)) {
        c.test("LocalizationGate / translation jump $distance at dt=100ms") {
            val g = gate(); check(g.accept(observation(), 1000))
            check(g.accept(observation(1, 1100, pose = Pose2(distance, 0.0, 0.0)), 1100) == accepted) { "Wrong translation jump decision: ${g.rejection}" }
        }
    }
    for ((angle, accepted) in listOf(0.15 to true, 0.150001 to false)) {
        c.test("LocalizationGate / angular jump $angle at dt=100ms") {
            val g = gate(); check(g.accept(observation(), 1000))
            check(g.accept(observation(1, 1100, pose = Pose2(0.0, 0.0, angle)), 1100) == accepted) { "Wrong angular jump decision: ${g.rejection}" }
        }
    }
    c.test("LocalizationGate / yaw jump wraps across plus-minus pi") {
        val g = gate(); check(g.accept(observation(pose = Pose2(0.0, 0.0, PI - 0.01)), 1000))
        check(g.accept(observation(1, 1100, pose = Pose2(0.0, 0.0, -PI + 0.01)), 1100)) { "Small wrapped rotation rejected: ${g.rejection}" }
    }
}

private val SAFE = SafetyInputs(true, true, true, 1.0)
private val FORWARD = MotionCommand(0.15, 0.2)
private fun runningGate(now: Long = 1000, maximumSpeed: Double = 0.15) = MotionGate(maximumSpeed).apply {
    check(arm(now, SAFE)) { "Fixture arm failed" }
    check(physicalStart(now, SAFE)) { "Fixture local start failed" }
}

private fun motionChecks(c: Checks) {
    c.test("MotionGate / startup requires arm and physical start") {
        val g = MotionGate(); check(g.state == SafetyState.DISARMED)
        stopped(g.filter(FORWARD, 1000, 1000, SAFE))
        check(!g.physicalStart(1000, SAFE)) { "Started without arm" }
        check(g.arm(1000, SAFE) && g.state == SafetyState.ARMED)
        stopped(g.filter(FORWARD, 1000, 1000, SAFE), "armed but not started")
        check(!g.arm(1000, SAFE)) { "Armed twice" }
        check(g.physicalStart(1000, SAFE) && g.state == SafetyState.RUNNING)
        check(!g.physicalStart(1000, SAFE)) { "Start was not edge-gated" }
        check(g.filter(FORWARD, 1000, 1000, SAFE) == FORWARD)
    }
    c.test("MotionGate / latched stop needs clear, re-arm, and new physical start") {
        val g = runningGate(); g.stop("test stop")
        check(g.state == SafetyState.LOCKED && g.reason == "test stop")
        stopped(g.filter(FORWARD, 1010, 1010, SAFE))
        check(!g.arm(1010, SAFE) && !g.physicalStart(1010, SAFE)) { "Locked gate restarted" }
        check(g.clearFault(1020, SAFE) && g.state == SafetyState.DISARMED)
        stopped(g.filter(FORWARD, 1020, 1020, SAFE), "clear is not start")
        check(!g.physicalStart(1020, SAFE))
        check(g.arm(1020, SAFE)); check(g.physicalStart(1020, SAFE))
        check(g.filter(FORWARD, 1020, 1020, SAFE) == FORWARD)
    }
    val unsafe = listOf(
        "hardware unavailable" to SAFE.copy(hardwareReady = false),
        "localization untrusted" to SAFE.copy(localizationTrusted = false),
        "invalid distances" to SAFE.copy(distancesValid = false),
        "collision" to SAFE.copy(collision = true), "emergency stop" to SAFE.copy(emergencyStop = true),
        "clearance exactly .5" to SAFE.copy(minClearanceM = 0.5),
        "clearance below .5" to SAFE.copy(minClearanceM = 0.499999),
        "NaN clearance" to SAFE.copy(minClearanceM = Double.NaN),
        "infinite clearance" to SAFE.copy(minClearanceM = Double.POSITIVE_INFINITY),
        "negative infinite clearance" to SAFE.copy(minClearanceM = Double.NEGATIVE_INFINITY))
    for ((name, input) in unsafe) c.test("MotionGate / $name locks and cannot clear while unsafe") {
        check(!input.safe)
        val g = runningGate(); stopped(g.filter(FORWARD, 1000, 1000, input))
        check(g.state == SafetyState.LOCKED && g.reason.isNotBlank())
        check(!g.clearFault(1001, input) && g.state == SafetyState.LOCKED)
        check(!g.arm(1001, SAFE) && !g.physicalStart(1001, SAFE))
        check(g.clearFault(1002, SAFE) && g.state == SafetyState.DISARMED)
    }
    for ((clearance, expected) in listOf(0.500001 to 0.08, 0.799999 to 0.08, 0.8 to 0.08, 0.800001 to 0.15)) {
        c.test("MotionGate / clearance $clearance speed cap $expected") {
            val g = runningGate(); val command = g.filter(FORWARD, 1000, 1000, SAFE.copy(minClearanceM = clearance))
            near(command.linearMps, expected, "linear cap"); near(command.angularRadps, 0.2, "angular preserved")
            check(g.state == SafetyState.RUNNING)
        }
    }
    c.test("MotionGate / translation capped as a vector (direction kept)") {
        val g = runningGate()
        val diagonal = g.filter(MotionCommand(0.15, 0.1, 0.15), 1000, 1000, SAFE.copy(minClearanceM = 0.6))
        near(hypot(diagonal.linearMps, diagonal.lateralMps), 0.08, "planar cap")
        near(diagonal.linearMps, diagonal.lateralMps, "direction"); near(diagonal.angularRadps, 0.1, "angular preserved")
        val reverse = runningGate().filter(MotionCommand(-0.15, 0.0), 1000, 1000, SAFE.copy(minClearanceM = 0.6))
        near(reverse.linearMps, -0.08, "reverse capped, not flipped")
    }
    c.test("MotionGate / slow cap never increases a lower request or custom maximum") {
        val g = runningGate(maximumSpeed = 0.05)
        near(g.filter(MotionCommand(0.05, 0.0), 1000, 1000, SAFE.copy(minClearanceM = 0.6)).linearMps, 0.05, "custom maximum")
        near(runningGate().filter(MotionCommand(0.03, 0.0), 1000, 1000, SAFE.copy(minClearanceM = 0.6)).linearMps, 0.03, "lower request")
    }
    for (age in listOf(149L, 150L)) c.test("MotionGate / request freshness ${age}ms") {
        val g = runningGate(); val command = g.filter(FORWARD, 1000, 1000 + age, SAFE)
        if (age == 149L) check(command == FORWARD && g.state == SafetyState.RUNNING)
        else { stopped(command); check(g.state == SafetyState.LOCKED) }
    }
    for (gap in listOf(199L, 200L)) c.test("MotionGate / fresh request after watchdog gap ${gap}ms") {
        val g = runningGate(); val command = g.filter(FORWARD, 1000 + gap, 1000 + gap, SAFE)
        if (gap == 199L) check(command == FORWARD && g.state == SafetyState.RUNNING)
        else { stopped(command); check(g.state == SafetyState.LOCKED) }
    }
    c.test("MotionGate / cached reads do not refresh original production time") {
        val g = runningGate()
        check(g.filter(FORWARD, 1100, 1100, SAFE) == FORWARD)
        for (now in listOf(1150L, 1200L, 1249L)) check(g.filter(FORWARD, 1100, now, SAFE) == FORWARD)
        stopped(g.filter(FORWARD, 1100, 1250, SAFE), "cached result at 150ms")
        check(g.state == SafetyState.LOCKED) { "Cached command kept gate alive" }
    }
    c.test("MotionGate / cached reads cannot extend 200ms watchdog") {
        val g = runningGate(); check(g.filter(FORWARD, 1000, 1149, SAFE) == FORWARD)
        stopped(g.filter(FORWARD, 1200, 1200, SAFE), "fresh result after cached read")
        check(g.state == SafetyState.LOCKED) { "Re-read moved watchdog timestamp" }
    }
    for ((name, produced, now) in listOf(
        Triple("negative production", -1L, 1000L), Triple("future production", 1001L, 1000L),
        Triple("pre-start production", 999L, 1000L), Triple("backwards clock", 999L, 999L),
        Triple("negative clock", 0L, -1L))) {
        c.test("MotionGate / $name locks") {
            val g = runningGate(); stopped(g.filter(FORWARD, produced, now, SAFE)); check(g.state == SafetyState.LOCKED)
        }
    }
    c.test("MotionGate / out-of-order production rejected even when fresh") {
        val g = runningGate(); check(g.filter(FORWARD, 1050, 1050, SAFE) == FORWARD)
        stopped(g.filter(FORWARD, 1049, 1060, SAFE)); check(g.state == SafetyState.LOCKED)
    }
    c.test("MotionGate / re-arm cannot use pre-start cached request") {
        val g = runningGate(); g.stop("test"); check(g.clearFault(1010, SAFE))
        check(g.arm(1010, SAFE)); check(g.physicalStart(1020, SAFE))
        stopped(g.filter(FORWARD, 1019, 1020, SAFE)); check(g.state == SafetyState.LOCKED)
    }
    for (command in listOf(MotionCommand(-0.150001, 0.0), MotionCommand(0.150001, 0.0),
        MotionCommand(0.0, 0.0, 0.150001), MotionCommand(0.0, 0.0, -0.150001),
        MotionCommand(0.1, -0.300001), MotionCommand(0.1, 0.300001))) {
        c.test("MotionGate / out-of-range request $command locks") {
            val g = runningGate(); stopped(g.filter(command, 1000, 1000, SAFE)); check(g.state == SafetyState.LOCKED)
        }
    }
    c.test("MotionGate / inclusive velocity endpoints and STOP remain running") {
        val g = runningGate()
        for (command in listOf(MotionCommand.STOP, MotionCommand(0.15, -0.3), MotionCommand(0.15, 0.3),
            MotionCommand(-0.15, 0.3), MotionCommand(0.0, 0.0, 0.15), MotionCommand(0.0, -0.3, -0.15))) {
            check(g.filter(command, 1000, 1000, SAFE) == command)
            check(g.state == SafetyState.RUNNING) { "A zero request is not a latched fault" }
        }
    }
    for (maximum in listOf(0.0, -0.1, 0.150001, Double.NaN, Double.POSITIVE_INFINITY)) {
        c.test("MotionGate / rejects maximumSpeed=$maximum") { rejects("maximumSpeed") { MotionGate(maximum) } }
    }
}

private fun hex(text: String) = text.trim().split(Regex("\\s+")).map { it.toInt(16).toByte() }.toByteArray()
private fun ByteArray.hexText() = joinToString(" ") { "%02X".format(it.toInt() and 255) }
private fun sameFrame(actual: WireFrame?, expected: WireFrame) {
    check(actual != null) { "Expected frame type=${expected.type} seq=${expected.sequence}; got null" }
    check(actual.type == expected.type && actual.sequence == expected.sequence && actual.session == expected.session &&
        actual.payload.contentEquals(expected.payload)) { "Frame mismatch: $actual, payload=${actual.payload.hexText()}" }
}

// Independent CRC/packet builder also allows CRC-valid invalid inputs that encode must reject.
private fun referenceCrc(bytes: ByteArray, start: Int = 0, end: Int = bytes.size): Int {
    var result = 0xffff
    for (i in start until end) {
        for (bit in 7 downTo 0) {
            val feedback = ((result ushr 15) xor ((bytes[i].toInt() ushr bit) and 1)) and 1
            result = (result shl 1) and 0xffff
            if (feedback != 0) result = result xor 0x1021
        }
    }
    return result
}
private fun rawWire(type: Int = 1, sequence: Long = 1, session: Long = 0x11223344L,
    payload: ByteArray = byteArrayOf(), version: Int = 2): ByteArray {
    val result = ByteArray(16 + payload.size)
    fun put(offset: Int, value: Long, size: Int) {
        repeat(size) { result[offset + it] = (value ushr (8 * it)).toByte() }
    }
    result[0] = 0xa5.toByte(); result[1] = 0x5a; result[2] = version.toByte(); result[3] = type.toByte()
    put(4, payload.size.toLong(), 2); put(6, sequence, 4); put(10, session, 4)
    payload.copyInto(result, 14)
    put(result.size - 2, referenceCrc(result, 2, result.size - 2).toLong(), 2)
    return result
}
private fun velocityPayload(linear: Int, angular: Int, lateral: Int = 0) = byteArrayOf(
    linear.toByte(), (linear shr 8).toByte(), lateral.toByte(), (lateral shr 8).toByte(),
    angular.toByte(), (angular shr 8).toByte())

private fun wireChecks(c: Checks) {
    // Golden bytes copied from firmware/esp32/tests/check_vectors.py, not generated by this implementation.
    val vectors = listOf(
        WireFrame(WireProtocol.STOP, 1, 0x11223344L) to hex("A5 5A 02 01 00 00 01 00 00 00 44 33 22 11 85 47"),
        WireFrame(WireProtocol.ARM_REQUEST, 2, 0x11223344L) to hex("A5 5A 02 02 00 00 02 00 00 00 44 33 22 11 0A F7"),
        WireFrame(WireProtocol.VELOCITY, 0x01020304L, 0x11223344L, hex("96 00 6A FF D4 FE")) to
            hex("A5 5A 02 03 06 00 04 03 02 01 44 33 22 11 96 00 6A FF D4 FE 06 BF"),
        WireFrame(WireProtocol.CLEAR_REQUEST, 5, 0x11223344L) to hex("A5 5A 02 05 00 00 05 00 00 00 44 33 22 11 AF 19"),
        WireFrame(WireProtocol.START_REQUEST, 6, 0x11223344L) to hex("A5 5A 02 06 00 00 06 00 00 00 44 33 22 11 20 A9"))
    c.test("WireProtocol / CRC-CCITT-FALSE standard oracle") {
        check(WireProtocol.crc("123456789".toByteArray(Charsets.US_ASCII)) == 0x29b1)
        check(WireProtocol.crc(byteArrayOf()) == 0xffff)
        val padded = "x123456789y".toByteArray(Charsets.US_ASCII)
        check(WireProtocol.crc(padded, 1, 10) == 0x29b1) { "CRC subrange is wrong" }
    }
    for ((frame, bytes) in vectors) {
        c.test("WireProtocol / firmware golden type=${frame.type}") {
            val encoded = WireProtocol.encode(frame)
            check(encoded.contentEquals(bytes)) { "Expected ${bytes.hexText()}, got ${encoded.hexText()}" }
            sameFrame(WireProtocol.decode(bytes), frame)
            check(rawWire(frame.type, frame.sequence, frame.session, frame.payload).contentEquals(bytes)) { "Independent builder disagrees" }
        }
        c.test("WireProtocol / every single-bit corruption type=${frame.type} rejected") {
            for (index in bytes.indices) for (bit in 0..7) {
                val corrupt = bytes.copyOf().apply { this[index] = (this[index].toInt() xor (1 shl bit)).toByte() }
                check(WireProtocol.decode(corrupt) == null) { "Accepted corruption at byte $index bit $bit" }
            }
        }
        c.test("WireProtocol / truncation and trailing bytes type=${frame.type} rejected") {
            for (size in 0 until bytes.size) check(WireProtocol.decode(bytes.copyOf(size)) == null) { "Accepted $size-byte prefix" }
            check(WireProtocol.decode(bytes + byteArrayOf(0)) == null)
        }
        c.test("FrameParser / every fragment boundary type=${frame.type}") {
            for (split in 0..bytes.size) {
                val parser = FrameParser()
                val frames = parser.feed(bytes.copyOfRange(0, split)) + parser.feed(bytes.copyOfRange(split, bytes.size))
                check(frames.size == 1) { "Split $split yielded ${frames.size} frames" }
                sameFrame(frames.single(), frame)
            }
        }
    }
    val (stopFrame, stopBytes) = vectors[0]
    c.test("WireProtocol / velocity golden helper and signed units") {
        check(WireProtocol.encode(WireProtocol.velocity(0x01020304L, 0x11223344L, 150, -150, -300)).contentEquals(vectors[2].second))
        val command = WireProtocol.command(vectors[2].first)
        check(command != null); near(command.linearMps, 0.15, "mm/s"); near(command.lateralMps, -0.15, "vy mm/s")
        near(command.angularRadps, -0.3, "mrad/s")
    }
    c.test("WireProtocol / STATUS v2 golden (48-byte payload, 8 clearances, 4 encoders, IMU)") {
        val golden = hex("""A5 5A 02 04 30 00 07 00 00 00 44 33 22 11 03 37 02 01 01 00 F4 01 20 03 FF FF 00 00 B0 04 A0 0F FA 00 FD 02 FB FF FF FF 70 11 01 00 00 00 00 80 FF FF FF 7F FE FF FF FF 51 FF FF 7F 00 80 E7 E5""")
        val status = StatusFrame(0x11223344L, 7, StatusFrame.STATE_RUNNING, 0x37, 0x0102,
            intArrayOf(1, 500, 800, 65535, 0, 1200, 4000, 250), 0xfd, 0x02,
            longArrayOf(-5, 70000, Int.MIN_VALUE.toLong(), Int.MAX_VALUE.toLong()), 0xfffffffeL, -175, 32767, -32768)
        val encoded = WireProtocol.encode(StatusFrame.encode(status))
        check(encoded.contentEquals(golden)) { "Expected ${golden.hexText()}, got ${encoded.hexText()}" }
        check(rawWire(4, 7, 0x11223344L, golden.copyOfRange(14, golden.size - 2)).contentEquals(golden)) { "Independent builder disagrees" }
        val decoded = StatusFrame.decode(WireProtocol.decode(golden)!!)
        check(decoded == status) { "STATUS roundtrip changed" }
        check(decoded!!.imuValid && decoded.pitchMrad == -175 && decoded.yawRateMradps == -32768)
        check(decoded.bumperMask == 2 && decoded.rangeValid(0) && !decoded.rangeValid(1) && !decoded.allRangesValid)
    }
    c.test("WireProtocol / unsigned sequence and session endpoints") {
        for (sequence in listOf(0L, 0xffffffffL)) for (session in listOf(1L, 0xffffffffL)) {
            val frame = WireFrame(WireProtocol.STOP, sequence, session)
            sameFrame(WireProtocol.decode(WireProtocol.encode(frame)), frame)
        }
    }
    for (session in listOf(-1L, 0L, 0x100000000L)) c.test("WireProtocol / invalid session $session") {
        val frame = WireFrame(WireProtocol.STOP, 0, session)
        rejects("session $session") { WireProtocol.encode(frame) }
        check(WireProtocol.command(WireFrame(WireProtocol.VELOCITY, 0, session, velocityPayload(100, 0))) == null)
    }
    for (sequence in listOf(-1L, 0x100000000L)) c.test("WireProtocol / invalid sequence $sequence") {
        rejects("sequence $sequence") { WireProtocol.encode(WireFrame(WireProtocol.STOP, sequence, 1)) }
        check(WireProtocol.command(WireFrame(WireProtocol.VELOCITY, sequence, 1, velocityPayload(100, 0))) == null)
    }
    for (type in listOf(-1, 0, 7, 255, 256)) c.test("WireProtocol / reserved type $type") {
        rejects("reserved type") { WireProtocol.encode(WireFrame(type, 1, 1)) }
        check(WireProtocol.decode(rawWire(type = type)) == null)
        check(WireProtocol.command(WireFrame(type, 1, 1, velocityPayload(100, 0))) == null)
    }
    for ((type, size) in listOf(1 to 1, 2 to 4, 3 to 0, 3 to 4, 3 to 5, 3 to 7, 3 to 48, 3 to 49, 4 to 0, 4 to 27, 4 to 41, 4 to 43, 5 to 1, 6 to 6)) {
        c.test("WireProtocol / invalid payload length type=$type size=$size") {
            rejects("payload length") { WireProtocol.encode(WireFrame(type, 1, 1, ByteArray(size))) }
            check(WireProtocol.decode(rawWire(type = type, payload = ByteArray(size))) == null)
        }
    }
    c.test("WireProtocol / CRC-valid zero session and wrong version rejected") {
        check(WireProtocol.decode(rawWire(session = 0)) == null)
        check(WireProtocol.decode(rawWire(version = 1)) == null) { "v1 two-wheel frame accepted" }
        check(WireProtocol.decode(rawWire(version = 3)) == null)
        check(WireProtocol.command(stopFrame) == null)
        check(WireProtocol.command(vectors[1].first) == null)
    }
    for (linear in listOf(-150, 0, 150)) for (lateral in listOf(-150, 0, 150)) for (angular in listOf(-300, 0, 300)) {
        c.test("WireProtocol / velocity inclusive range $linear,$lateral,$angular") {
            val frame = WireProtocol.velocity(1, 1, linear, lateral, angular)
            val decoded = WireProtocol.decode(WireProtocol.encode(frame))
            sameFrame(decoded, frame)
            val command = WireProtocol.command(decoded!!)
            check(command != null); near(command.linearMps, linear / 1000.0, "linear")
            near(command.lateralMps, lateral / 1000.0, "lateral"); near(command.angularRadps, angular / 1000.0, "angular")
        }
    }
    for ((linear, lateral, angular) in listOf(Triple(-151, 0, 0), Triple(151, 0, 0), Triple(0, -151, 0), Triple(0, 151, 0),
        Triple(0, 0, -301), Triple(0, 0, 301), Triple(-32768, 0, 0), Triple(32767, 0, 0), Triple(0, -32768, 0),
        Triple(0, 32767, 0), Triple(0, 0, -32768), Triple(0, 0, 32767))) {
        c.test("WireProtocol / out-of-range velocity $linear,$lateral,$angular") {
            rejects("velocity helper range") { WireProtocol.velocity(1, 1, linear, lateral, angular) }
            // Structural decode is allowed; semantic conversion must never authorize the bad velocity.
            val frame = WireProtocol.decode(rawWire(type = 3, payload = velocityPayload(linear, angular, lateral)))
            check(frame == null || WireProtocol.command(frame) == null) { "Unsafe velocity became a MotionCommand" }
        }
    }
    c.test("FrameParser / noise, concatenated frames and single-byte fragments") {
        val parser = FrameParser()
        val stream = hex("00 FF A5 A5 00 5A 7F") + vectors.flatMap { it.second.toList() }.toByteArray()
        val frames = stream.flatMap { parser.feed(byteArrayOf(it)) }
        check(frames.size == vectors.size) { "Expected ${vectors.size} frames, got ${frames.size}" }
        frames.zip(vectors).forEach { (actual, vector) -> sameFrame(actual, vector.first) }
        check(parser.feed(byteArrayOf()).isEmpty())
    }
    c.test("FrameParser / reset discards incomplete frame") {
        val parser = FrameParser(); check(parser.feed(stopBytes.copyOfRange(0, 10)).isEmpty())
        parser.reset()
        check(parser.feed(stopBytes.copyOfRange(10, stopBytes.size)).isEmpty()) { "Reset kept partial frame" }
        sameFrame(parser.feed(stopBytes).single(), stopFrame)
        parser.reset(); parser.reset(); check(parser.feed(byteArrayOf()).isEmpty())
    }
    val malformedStreams = listOf(
        "bad CRC" to stopBytes.copyOf().apply { this[lastIndex] = (this[lastIndex].toInt() xor 1).toByte() },
        "bad version" to rawWire(version = 1), "zero session" to rawWire(session = 0),
        "reserved STATUS" to rawWire(type = 4), "unsupported type" to rawWire(type = 255),
        "invalid length 49" to hex("A5 5A 02 03 31 00"),
        "invalid length 65535" to hex("A5 5A 02 03 FF FF"),
        "v1 velocity length 4" to hex("A5 5A 02 03 04 00"),
        "STOP payload length 4" to rawWire(type = 1, payload = ByteArray(4)),
        "VELOCITY payload length 0" to rawWire(type = 3),
        "STATUS with a wrong length 47" to hex("A5 5A 02 04 2F 00"))
    for ((name, bad) in malformedStreams) c.test("FrameParser / recovery after $name") {
        val parser = FrameParser(); val frames = parser.feed(bad + stopBytes)
        check(frames.size == 1) { "$name yielded ${frames.size} frames, expected only following STOP" }
        sameFrame(frames.single(), stopFrame)
    }
    c.test("FrameParser / embedded valid sync survives corrupt outer packet") {
        val badPrefix = hex("A5 5A 02 03 06 00")
        val frames = FrameParser().feed(badPrefix + stopBytes)
        check(frames.size == 1) { "Sliding recovery lost valid embedded frame" }
        sameFrame(frames.single(), stopFrame)
    }
    c.test("FrameParser / long noise remains recoverable") {
        val parser = FrameParser()
        check(parser.feed(ByteArray(100_000) { if (it % 2 == 0) 0xa5.toByte() else 0 }).isEmpty())
        sameFrame(parser.feed(stopBytes).single(), stopFrame)
    }
}

private fun webConfigChecks(c: Checks) {
    val fixture = File("config/web-default.json").readText(Charsets.UTF_8)
    c.test("WebConfig / shared JS default and roundtrip") {
        val config = WebConfigCodec.decode(fixture)
        check(config.get("revision").asLong == 0L)
        check(WebConfigCodec.decode(config.toString()) == config)
    }
    for (key in listOf("schemaVersion", "revision", "map", "safety", "camera", "voice", "chat", "power", "budget")) {
        c.test("WebConfig / missing $key") {
            val config = JsonParser.parseString(fixture).asJsonObject
            config.remove(key)
            rejects(key) { WebConfigCodec.decode(config.toString()) }
        }
    }
    val invalidValues = listOf(
        Triple("safety", "stopDistanceM", 0.3), Triple("safety", "sensorSlotMs", 90.0),
        Triple("power", "targetHours", 1.0), Triple("budget", "limitCny", 1001.0),
        Triple("voice", "rate", 5.0), Triple("camera", "width", 0.0)
    )
    for ((group, key, value) in invalidValues) c.test("WebConfig / baseline $group.$key") {
        val config = JsonParser.parseString(fixture).asJsonObject
        config.getAsJsonObject(group).addProperty(key, value)
        rejects(key) { WebConfigCodec.decode(config.toString()) }
    }
    c.test("WebConfig / credential field rejected") {
        val config = JsonParser.parseString(fixture).asJsonObject
        config.getAsJsonObject("chat").addProperty("apiKey", "not-a-secret")
        rejects("apiKey") { WebConfigCodec.decode(config.toString()) }
    }
    c.test("WebConfig / real mode rejected") {
        val config = JsonParser.parseString(fixture).asJsonObject
        config.getAsJsonObject("map").addProperty("simulationOnly", false)
        rejects("real") { WebConfigCodec.decode(config.toString()) }
    }
    c.test("WebConfig / comments and trailing JSON rejected") {
        rejects("comment") { WebConfigCodec.decode("/*comment*/$fixture") }
        rejects("trailing") { WebConfigCodec.decode("$fixture {}") }
    }
    c.test("WebConfig / numeric strings rejected") {
        val config = JsonParser.parseString(fixture).asJsonObject
        config.getAsJsonObject("safety").addProperty("stopDistanceM", "0.5")
        rejects("numeric string") { WebConfigCodec.decode(config.toString()) }
    }
}

fun main() {
    val checks = Checks()
    webConfigChecks(checks)
    geometryChecks(checks)
    mapChecks(checks)
    plannerChecks(checks)
    followerChecks(checks)
    localizationChecks(checks)
    motionChecks(checks)
    wireChecks(checks)
    navChecks(checks)
    authorityAndHttpChecks(checks)
    checks.finish()
    extendedWebConfigChecks()
}
