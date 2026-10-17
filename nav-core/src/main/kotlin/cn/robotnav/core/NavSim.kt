package cn.robotnav.core

import com.google.gson.JsonObject
import java.io.File
import java.net.InetAddress
import kotlin.system.exitProcess

/** PC simulator runtime: the real NavigationLoop driven by SimHarness on a simulated clock. */
class SimRuntime(val harness:SimHarness):NavRuntime {
    override val nav get()=harness.nav
    override val simulation=true
    override fun nowMs()=harness.nowMs
    /** Simulation-only knobs exposed to the on-board controller for demonstrations and tests. */
    fun control(name:String,body:JsonObject) {
        fun flag()=body["value"]?.takeIf { it.isJsonPrimitive && it.asJsonPrimitive.isBoolean }?.asBoolean ?: throw AuthorityError(422,"value 应为布尔值")
        when(name) {
            "keyAllowed" -> harness.mcu.keyAllowed=flag()
            "estopOnline" -> harness.mcu.estopOnline=flag()
            "estopReleased" -> harness.mcu.estopReleased=flag()
            "camera" -> harness.cameraEnabled=flag()
            "gnss" -> harness.gnssEnabled=flag()
            "rtkFloat" -> harness.gnss?.quality=if(flag()) 5 else 4
            "lidar" -> harness.lidarEnabled=flag()
            "serial" -> harness.serialConnected=flag()
            "unknownObstacle" -> {
                val arr=body["value"]?.takeIf { it.isJsonArray }?.asJsonArray ?: throw AuthorityError(422,"value 应为多边形")
                val poly=arr.map { p -> val a=p.asJsonArray; Vec2(a[0].asDouble,a[1].asDouble) }
                if(poly.size !in 3..64) throw AuthorityError(422,"多边形顶点数须为3至64")
                harness.world.unknown.add(poly)
            }
            "clearUnknown" -> { harness.world.unknown.clear(); if(harness.person!=null) { harness.person=null; harness.personRoute=emptyList() } }
            // Demo badge wearer: appears in front of the start pose, then walks a loop round the block; false removes them.
            "personWalk" -> if(flag()) {
                harness.person=Vec2(3.6,4.0)
                harness.personRoute=listOf(Vec2(3.6,1.5),Vec2(8.0,1.5),Vec2(8.0,6.5),Vec2(2.0,6.5),Vec2(2.0,4.0),Vec2(3.6,4.0))
            } else { harness.person=null; harness.personRoute=emptyList() }
            else -> throw AuthorityError(422,"未知仿真控制项")
        }
    }
}

private fun allowedBind(host:String):Boolean {
    val parts=host.split(".").mapNotNull { it.toIntOrNull() }
    if(parts.size!=4 || parts.any { it !in 0..255 }) return false
    val (a,b)=parts
    return a==127 || a==10 || (a==172 && b in 16..31) || (a==192 && b==168)
}

/**
 * nav-sim: java -cp ... cn.robotnav.core.NavSimKt [--port 8766] [--bind 127.0.0.1] [--data-dir DIR]
 *          [--static web/public] [--allow-lan-http] [--manual] [--follow] [--site hall|playground]
 * Credentials live in DIR (access.json, assistant.token) and are never printed.
 */
fun main(args:Array<String>) {
    var port=8766; var bind="127.0.0.1"; var dataDir=File("web/.nav-sim-data"); var staticRoot=File("web/public")
    var lanHttp=false; var manual=false; var follow=false; var site="hall"
    var i=0
    while(i<args.size) {
        when(args[i]) {
            "--port" -> port=args.getOrNull(++i)?.toIntOrNull()?.takeIf { it in 1024..65535 } ?: fail("端口须在1024..65535")
            "--bind" -> bind=args.getOrNull(++i) ?: fail("缺少 --bind 值")
            "--data-dir" -> dataDir=File(args.getOrNull(++i) ?: fail("缺少 --data-dir 值"))
            "--static" -> staticRoot=File(args.getOrNull(++i) ?: fail("缺少 --static 值"))
            "--allow-lan-http" -> lanHttp=true
            "--manual" -> manual=true
            "--follow" -> follow=true
            "--site" -> site=args.getOrNull(++i)?.takeIf { it=="hall" || it=="playground" } ?: fail("--site 只能是 hall 或 playground")
            else -> fail("未知参数 ${args[i]}")
        }
        i++
    }
    if(!allowedBind(bind)) fail("只能绑定回环或私网 IPv4，禁止 0.0.0.0")
    val loopback=bind.startsWith("127.")
    if(!loopback && !lanHttp) fail("局域网明文 HTTP 需显式 --allow-lan-http（仅限隔离网络联调）")
    val nav=NavConfig(manualEnabled=manual,follow=FollowConfig(enabled=follow),gnss=if(site=="playground") simPlaygroundGnss() else null)
    val harness=if(site=="playground") SimHarness(simPlaygroundMap(),Pose2(5.0,5.0,0.0),nav)
        else SimHarness(simHallMap(),Pose2(1.5,4.0,0.0),nav)
    val runtime=SimRuntime(harness)
    val credentials=try { Credentials.loadOrCreate(dataDir) } catch(e:IllegalStateException) { fail(e.message ?: "凭据错误") }
    val authority=NavAuthority(runtime,credentials,dataDir)
    val root=staticRoot.canonicalFile
    val statics=StaticSource { p ->
        val f=File(root,p).canonicalFile
        if(f.path.startsWith(root.path+File.separator) && f.isFile) f.readBytes() else null
    }
    val hosts=mutableSetOf("$bind:$port"); if(loopback) hosts.add("localhost:$port")
    val server=NavHttpServer(authority,bind,port,hosts,statics,false) { name,body -> runtime.control(name,body) }
    server.start(5000,true)
    Runtime.getRuntime().addShutdownHook(Thread { authority.shutdown(); server.stop() })
    println("导航仿真已启动：http://$bind:$port/  （网络仿真，无真实动力）")
    println("凭据文件：${File(dataDir,"access.json").path}、${File(dataDir,"assistant.token").path}（内容不打印）")
    println("大屏只读页：http://$bind:$port/remote/display.html")
    var next=System.nanoTime()
    while(true) {
        synchronized(authority) { harness.step(50); authority.afterTick() }
        next+=50_000_000L
        val sleep=(next-System.nanoTime())/1_000_000
        if(sleep>0) Thread.sleep(sleep) else next=System.nanoTime()
    }
}

private fun fail(message:String):Nothing { System.err.println(message); exitProcess(2) }
