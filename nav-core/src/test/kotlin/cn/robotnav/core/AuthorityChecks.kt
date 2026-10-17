package cn.robotnav.core

import com.google.gson.JsonArray
import com.google.gson.JsonObject
import com.google.gson.JsonParser
import java.io.File
import java.net.HttpURLConnection
import java.net.ServerSocket
import java.net.Socket
import java.nio.file.Files

private val CONTROLLER="c".repeat(64)
private val OBSERVER="0".repeat(64)
private val ASSISTANT="a".repeat(64)

private class Fixture(dir:File?=null,planner:(Runnable)->Unit=NavAuthority.inlinePlanner) {
    val harness=SimHarness(simHallMap(),Pose2(1.5,4.0,0.0),NavConfig(manualEnabled=true))
    val runtime=SimRuntime(harness)
    val dataDir=dir ?: Files.createTempDirectory("nav-authority").toFile()
    val authority=NavAuthority(runtime,Credentials(CONTROLLER,OBSERVER,ASSISTANT),dataDir,planExecutor=planner)
    val controller=authority.identify(CONTROLLER)!!
    private var seq=0L
    var leaseId=""
    fun step(ms:Long) { val end=harness.nowMs+ms; while(harness.nowMs<end) synchronized(authority) { harness.step(50); authority.afterTick() } }
    fun lease(id:NavAuthority.Identity=controller):JsonObject { seq=0; return authority.acquire(id,obj("owner" to "测试")).also { leaseId=it["leaseId"].asString } }
    fun cmd(action:String,vararg args:Any,id:NavAuthority.Identity=controller):JsonObject {
        val a=JsonArray(); args.forEach { add(a,it) }
        return authority.command(id,JsonObject().apply { addProperty("bootId",authority.bootId); addProperty("leaseId",leaseId)
            addProperty("sequence",++seq); addProperty("action",action); add("args",a) })
    }
    fun navState(id:NavAuthority.Identity=controller)=authority.state(id)["nav"].asJsonObject["state"].asString
}
private fun add(a:JsonArray,v:Any) { when(v) { is String -> a.add(v); is Number -> a.add(v); is JsonArray -> a.add(v); else -> error("arg") } }
private fun obj(vararg kv:Pair<String,Any>)=JsonObject().apply { kv.forEach { (k,v) -> when(v) { is String -> addProperty(k,v); is Number -> addProperty(k,v); is JsonArray -> add(k,v); is JsonObject -> add(k,v) } } }
private fun pt(x:Double,y:Double)=JsonArray().apply { add(x); add(y) }
private fun status(body:()->Unit):Int = try { body(); 200 } catch(e:AuthorityError) { e.status }

private fun Checks.authorityChecks() {
    test("Authority / identities and credential separation") {
        val f=Fixture()
        check(f.authority.identify(CONTROLLER)?.role==Role.CONTROLLER && f.authority.identify(OBSERVER)?.role==Role.OBSERVER)
        check(f.authority.identify(ASSISTANT)?.role==Role.ASSISTANT && f.authority.identify("b".repeat(64))==null && f.authority.identify("x")==null)
        rejects("duplicate credentials") { Credentials(CONTROLLER,CONTROLLER,ASSISTANT) }
    }
    test("Authority / single lease, strict sequence, expiry locks") {
        val f=Fixture(); f.step(600); f.lease()
        check(status { f.authority.acquire(f.controller,obj("owner" to "B")) }==409) { "second lease granted" }
        f.cmd("clearFaults"); check(f.navState()=="IDLE")
        check(status { f.authority.command(f.controller,obj("bootId" to f.authority.bootId,"leaseId" to f.leaseId,"sequence" to 1,"action" to "heartbeat")) }==409) { "replayed sequence" }
        check(status { f.authority.command(f.controller,obj("bootId" to "old","leaseId" to f.leaseId,"sequence" to 99,"action" to "heartbeat")) }==409)
        f.step(1600)
        check(f.navState()=="LOCKED" && f.authority.state(f.controller)["lease"].isJsonNull) { "lease did not expire" }
        check(status { f.authority.acquire(f.authority.identify(OBSERVER)!!,obj("owner" to "x")) }==403) { "observer took control" }
    }
    test("Authority / phone pairing: code, cooldown, approval, one-time token") {
        val f=Fixture(); f.step(200); f.lease()
        check(status { f.authority.pairRequest(obj("code" to "123456","device" to "手机")) }==403) { "pairing without open code" }
        val code=f.cmd("openPairing")["result"].asJsonObject["pairCode"].asString
        check(code.matches(Regex("[0-9]{6}")))
        repeat(5) { check(status { f.authority.pairRequest(obj("code" to if(code=="000000") "111111" else "000000","device" to "坏人")) }==403) }
        check(status { f.authority.pairRequest(obj("code" to code,"device" to "手机")) }in setOf(403,429)) { "code survived 5 failures" }
        check(status { f.cmd("openPairing") }==429) { "cooldown not enforced" }
        f.step(61_000); f.lease()
        val code2=f.cmd("openPairing")["result"].asJsonObject["pairCode"].asString
        val req=f.authority.pairRequest(obj("code" to code2,"device" to "我的手机"))["requestId"].asString
        check(f.authority.pairStatus(obj("requestId" to req))["status"].asString=="pending")
        check(f.authority.state(f.controller)["pairing"].asJsonObject["requests"].asJsonArray.size()==1)
        f.cmd("approvePairing",req)
        val reply=f.authority.pairStatus(obj("requestId" to req))
        check(reply["status"].asString=="approved")
        val token=reply["token"].asString
        check(status { f.authority.pairStatus(obj("requestId" to req)) }==404) { "token delivered twice" }
        val phone=f.authority.identify(token) ?: error("paired token not accepted")
        check(phone.role==Role.REMOTE)
        check(f.authority.state(phone).has("pairing").not()) { "pairing code leaked to phone" }
        f.cmd("release")
        val lease=f.lease(phone)
        check(lease["ttlMs"].asLong==500L)
        check(status { f.cmd("openPairing",id=phone) }==403) { "phone opened pairing" }
    }
    test("Authority / phone start needs slide confirmation; MCU still enforces the key switch") {
        val f=Fixture(); f.step(200); f.lease(); val code=f.cmd("openPairing")["result"].asJsonObject["pairCode"].asString
        val req=f.authority.pairRequest(obj("code" to code,"device" to "手机"))["requestId"].asString
        f.cmd("approvePairing",req); val phone=f.authority.identify(f.authority.pairStatus(obj("requestId" to req))["token"].asString)!!
        f.cmd("release"); f.lease(phone)
        f.cmd("clearFaults",id=phone); f.cmd("selectTarget",pt(3.2,4.0),id=phone); f.cmd("plan",id=phone)
        check(f.navState(phone)=="READY") { f.authority.state(phone)["nav"].toString() }
        check(status { f.cmd("start",id=phone) }==422) { "phone start without slide confirmation" }
        f.harness.mcu.keyAllowed=false
        f.cmd("start","slide-confirmed",id=phone)
        repeat(40) { f.step(50); f.cmd("heartbeat",id=phone) }
        val s=f.authority.state(phone)["nav"].asJsonObject
        check(s["state"].asString=="LOCKED" && s["reason"].asString.contains("钥匙")) { s.toString() }
    }
    test("Authority / phone lease loss while running locks the car") {
        val f=Fixture(); f.step(600); f.lease(); val code=f.cmd("openPairing")["result"].asJsonObject["pairCode"].asString
        val req=f.authority.pairRequest(obj("code" to code,"device" to "手机"))["requestId"].asString
        f.cmd("approvePairing",req); val phone=f.authority.identify(f.authority.pairStatus(obj("requestId" to req))["token"].asString)!!
        f.cmd("release"); f.lease(phone)
        f.cmd("clearFaults",id=phone); f.cmd("selectTarget",pt(3.5,4.0),id=phone); f.cmd("plan",id=phone)
        f.cmd("start","slide-confirmed",id=phone)
        repeat(30) { f.step(100); f.cmd("heartbeat",id=phone) }
        check(f.navState(phone)=="RUNNING") { f.authority.state(phone)["nav"].toString() }
        f.step(600) // the phone stops sending heartbeats (screen locked / Wi-Fi lost)
        check(f.navState(phone)=="LOCKED") { "kept running without the phone" }
        check(f.authority.softStop(f.controller,JsonObject())["nav"].asJsonObject["state"].asString=="LOCKED") { "tablet stop without lease" }
        check(status { f.authority.softStop(f.authority.identify(OBSERVER)!!,JsonObject()) }==403)
        check(f.navState(phone)=="LOCKED") { "kept running without the phone" }
    }
    test("Authority / assistant proposal needs human adoption; assistant stop revokes the lease") {
        val f=Fixture(); f.step(600); f.lease(); f.cmd("clearFaults")
        val s=f.authority.assistantState()
        check(status { f.authority.proposeGoal(obj("bootId" to s["bootId"].asString,"configRevision" to 99,"target" to pt(3.0,4.0))) }==409)
        check(status { f.authority.proposeGoal(obj("bootId" to s["bootId"].asString,"configRevision" to 0,"target" to pt(5.0,4.0))) }==422) { "goal inside block" }
        val proposed=f.authority.proposeGoal(obj("bootId" to s["bootId"].asString,"configRevision" to 0,"target" to pt(3.2,4.0)))
        val goal=proposed["pendingGoal"].asJsonObject["id"].asString
        check(f.navState()=="IDLE") { "proposal changed navigation" }
        f.cmd("acceptGoal",goal)
        check(f.navState()=="READY")
        val stopped=f.authority.assistantStop()
        check(stopped["state"].asString=="LOCKED" && f.authority.state(f.controller)["lease"].isJsonNull)
        check(proposed.keySet()==setOf("bootId","configRevision","simulationOnly","hardwareEnabled","state","reason","pose","target","pendingGoal"))
    }
    test("Authority / operator obstacle bumps the map revision and drops stale proposals") {
        val f=Fixture(); f.step(600); f.lease(); f.cmd("clearFaults")
        f.authority.proposeGoal(obj("bootId" to f.authority.bootId,"configRevision" to 0,"target" to pt(3.0,6.5)))
        val poly=JsonArray().apply { add(pt(7.0,1.0)); add(pt(7.5,1.0)); add(pt(7.5,1.5)) }
        f.cmd("addObstacle",poly)
        val st=f.authority.state(f.controller)
        check(st["mapRevision"].asInt==1 && st["pendingGoal"].isJsonNull)
        check(f.authority.mapView()["obstacles"].asJsonArray.size()==2)
    }
    test("Authority / manual drive: hold to move, release stops") {
        val f=Fixture(); f.step(600); f.lease(); f.cmd("clearFaults"); f.cmd("startManual")
        repeat(10) { f.step(50); f.cmd("heartbeat") }
        check(f.navState()=="RUNNING") { f.authority.state(f.controller)["nav"].toString() }
        val x0=f.harness.plant.pose.x
        repeat(30) { f.cmd("manualDrive",0.08,0.0); f.step(100) }
        check(f.harness.plant.pose.x-x0>0.1) { "did not move" }
        // Mecanum: sideways (third argument) and reverse are ordinary manual moves.
        val y0=f.harness.plant.pose.y; val x1=f.harness.plant.pose.x
        repeat(30) { f.cmd("manualDrive",0.0,0.0,0.08); f.step(100) }
        check(f.harness.plant.pose.y-y0>0.1 && kotlin.math.abs(f.harness.plant.pose.x-x1)<0.05) { "did not strafe left: ${f.harness.plant.pose}" }
        repeat(20) { f.cmd("manualDrive",-0.06,0.0); f.step(100) }
        check(f.navState()=="RUNNING" && f.harness.plant.pose.x<x1-0.05) { "reverse did not move back: ${f.harness.plant.pose} ${f.navState()}" }
        check(f.harness.maxEnvelopeSeen<=0.1+1e-6) { "envelope exceeded: ${f.harness.maxEnvelopeSeen}" }
        check(status { f.cmd("manualDrive",0.0,0.0,0.0,0.0) }==422) { "four-argument manual drive accepted" }
        f.step(1000); check(kotlin.math.abs(f.harness.plant.linear)<1e-3 && kotlin.math.abs(f.harness.plant.lateral)<1e-3) { "release did not stop: v=${f.harness.plant.linear} vy=${f.harness.plant.lateral} w=${f.harness.plant.angular} ${f.authority.state(f.controller)["nav"]}" }
    }
    test("Authority / planning runs off the lock: heartbeats continue, result applied later") {
        val f=Fixture(planner=NavAuthority.backgroundPlanner); f.step(600); f.lease(); f.cmd("clearFaults")
        f.cmd("selectTarget",pt(8.5,4.0)); f.cmd("plan")
        var sawPlanning=false; var heartbeats=0
        val deadline=System.nanoTime()+20_000_000_000L
        while(System.nanoTime()<deadline) {
            val st=f.navState(); if(st=="PLANNING") sawPlanning=true
            if(st!="PLANNING") break
            f.cmd("heartbeat"); heartbeats++; Thread.sleep(10)
        }
        check(f.navState()=="READY") { f.authority.state(f.controller)["nav"].toString() }
        check(sawPlanning && heartbeats>0) { "planning was not observable/asynchronous" }
    }
    test("Authority / stale plan results are discarded; operator obstacles can be undone") {
        val f=Fixture(); f.step(600); f.lease(); f.cmd("clearFaults")
        val poly=JsonArray().apply { add(pt(7.0,1.0)); add(pt(7.5,1.0)); add(pt(7.5,1.5)) }
        f.cmd("addObstacle",poly); check(f.authority.mapView()["operatorObstacles"].asInt==1)
        f.cmd("removeObstacle"); check(f.authority.mapView()["operatorObstacles"].asInt==0 && f.authority.mapView()["obstacles"].asJsonArray.size()==1)
        check(status { f.cmd("removeObstacle") }==409) { "base map obstacle removed" }
        val nav=f.runtime.nav
        nav.selectTarget(Vec2(3.2,4.0)); val job=nav.beginPlan(null,f.harness.nowMs)!!
        nav.selectTarget(Vec2(3.0,4.0))
        check(!nav.finishPlan(job,job.run()) && nav.state==NavState.IDLE && nav.path.isEmpty()) { "stale plan applied" }
    }
    test("Authority / faults persist across a restart") {
        val f=Fixture(); f.step(200); f.lease(); f.cmd("injectFault","estop")
        check(File(f.dataDir,"faults.json").readText().contains("estop"))
        val again=Fixture(f.dataDir)
        val s=again.authority.state(again.controller)["nav"].asJsonObject
        check(s["state"].asString=="LOCKED" && s["faults"].asJsonArray.any { it.asString=="estop" })
    }
}

private fun http(port:Int,method:String,path:String,token:String?=null,body:String?=null,host:String="127.0.0.1:$port",
    robotHeader:Boolean=true):Pair<Int,String> {
    // Raw socket so the Host header can be forged (HttpURLConnection fixes it).
    Socket("127.0.0.1",port).use { s ->
        s.soTimeout=5000
        val bytes=body?.toByteArray(Charsets.UTF_8)
        val req=StringBuilder("$method $path HTTP/1.1\r\nHost: $host\r\nConnection: close\r\n")
        if(token!=null) req.append("Authorization: Bearer $token\r\n")
        if(bytes!=null) { req.append("Content-Type: application/json\r\nContent-Length: ${bytes.size}\r\n"); if(robotHeader) req.append("X-Robot-Request: 1\r\n") }
        req.append("\r\n")
        s.getOutputStream().write(req.toString().toByteArray()); if(bytes!=null) s.getOutputStream().write(bytes)
        val text=s.getInputStream().readBytes().toString(Charsets.UTF_8)
        val code=text.substringAfter(" ").take(3).toInt()
        return code to text.substringAfter("\r\n\r\n")
    }
}

private fun Checks.httpChecks() {
    test("HTTP / auth, host, query, header and status codes") {
        val f=Fixture()
        val port=ServerSocket(0).use { it.localPort }
        val server=NavHttpServer(f.authority,"127.0.0.1",port,setOf("127.0.0.1:$port"),
            StaticSource { if(it=="remote/index.html") "<!doctype html>ok".toByteArray() else null })
        server.start(5000,true)
        try {
            check(http(port,"GET","/api/state").first==401)
            val ok=http(port,"GET","/api/state",CONTROLLER)
            check(ok.first==200 && JsonParser.parseString(ok.second).asJsonObject["bootId"].asString==f.authority.bootId)
            check(http(port,"GET","/api/state",CONTROLLER,host="evil.example:$port").first==403)
            check(http(port,"GET","/api/state?x=1",CONTROLLER).first==400)
            check(http(port,"POST","/api/lease",CONTROLLER,"{\"owner\":\"x\"}",robotHeader=false).first==403)
            check(http(port,"POST","/api/lease",CONTROLLER,"{\"owner\":\"x\",\"extra\":1}").first==422) { "422 not preserved" }
            check(http(port,"GET","/api/assistant/state",CONTROLLER).first==403)
            check(http(port,"POST","/api/control",OBSERVER,"{}").first==403)
            check(http(port,"GET","/").let { it.first==200 && it.second.contains("ok") })
            check(http(port,"GET","/secret.txt").first==404)
            val stop=(1..10).map { http(port,"POST","/api/assistant/stop",ASSISTANT,"{}").first }
            check(stop.all { it==200 }) { "assistant stop rate limited: $stop" }
            val reads=(1..12).map { http(port,"GET","/api/assistant/state",ASSISTANT).first }
            check(reads.contains(429)) { "assistant reads not rate limited" }
        } finally { server.stop() }
    }
}

internal fun authorityAndHttpChecks(c:Checks) { c.authorityChecks(); c.httpChecks() }
