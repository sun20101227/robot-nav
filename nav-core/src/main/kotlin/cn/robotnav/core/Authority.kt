package cn.robotnav.core

import com.google.gson.JsonArray
import com.google.gson.JsonElement
import com.google.gson.JsonNull
import com.google.gson.JsonObject
import java.io.File
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.UUID

class AuthorityError(val status:Int,message:String):Exception(message)

enum class Role { CONTROLLER, REMOTE, OBSERVER, ASSISTANT }

/** Something that owns the navigation loop and its clock (tablet hardware or the PC simulator). */
interface NavRuntime {
    val nav:NavigationLoop
    val simulation:Boolean
    fun nowMs():Long
}

/** Local credentials: controller and observer in access.json, assistant in assistant.token. Never logged. */
class Credentials(val controller:String,val observer:String,val assistant:String) {
    init {
        val all=listOf(controller,observer,assistant)
        require(all.all { it.matches(HEX64) } && all.toSet().size==3) { "凭据无效或重复" }
    }
    companion object {
        val HEX64=Regex("[a-f0-9]{64}")
        private val random=SecureRandom()
        fun newToken():String { val b=ByteArray(32); random.nextBytes(b); return b.joinToString("") { "%02x".format(it.toInt() and 255) } }
        private fun writeNew(file:File,text:String) {
            file.parentFile?.mkdirs()
            check(file.createNewFile()) { "凭据文件已存在，拒绝覆盖" }
            file.setReadable(false,false); file.setReadable(true,true); file.setWritable(false,false); file.setWritable(true,true)
            file.writeText(text,Charsets.UTF_8)
        }
        /** Load or create; a corrupt file is an error (never silently replaced). */
        fun loadOrCreate(dir:File):Credentials {
            val access=File(dir,"access.json"); val assistant=File(dir,"assistant.token")
            if(!access.exists()) writeNew(access,"{\n  \"controller\": \"${newToken()}\",\n  \"observer\": \"${newToken()}\"\n}\n")
            if(!assistant.exists()) writeNew(assistant,newToken()+"\n")
            try {
                val o=com.google.gson.JsonParser.parseString(access.readText(Charsets.UTF_8)).asJsonObject
                require(o.keySet()==setOf("controller","observer"))
                return Credentials(o["controller"].asString,o["observer"].asString,assistant.readText(Charsets.UTF_8).trim())
            } catch(e:Exception) { throw IllegalStateException("凭据文件损坏，拒绝启动；请保留文件并人工恢复") }
        }
    }
}

/**
 * Operation logic around the single NavigationLoop: identities, one control lease at a time,
 * phone pairing, assistant proposals, rate limits and fault persistence. HTTP-agnostic; the
 * transport layer calls these methods. All public methods are synchronized on this object.
 */
class NavAuthority(val runtime:NavRuntime,private val credentials:Credentials,private val dataDir:File?,
    private val localLeaseMs:Long=1500,private val remoteLeaseMs:Long=500,private val uuid:()->String={ UUID.randomUUID().toString() },
    /** Where path planning runs; default is a background thread so heartbeats and stops are never blocked. */
    private val planExecutor:(Runnable)->Unit=backgroundPlanner) {
    companion object {
        private val plannerPool=java.util.concurrent.Executors.newSingleThreadExecutor { r -> Thread(r,"nav-planner").apply { isDaemon=true } }
        val backgroundPlanner:(Runnable)->Unit={ r -> plannerPool.execute(r) }
        val inlinePlanner:(Runnable)->Unit={ r -> r.run() }
    }
    val bootId:String=uuid()
    private val nav get()=runtime.nav
    private data class Lease(val id:String,val owner:String,val role:Role,val deviceId:String?,val ttlMs:Long,var expires:Long,var sequence:Long)
    private data class PendingGoal(val id:String,val target:Vec2,val revision:Int,val expires:Long)
    private data class PairRequest(val id:String,val device:String,val created:Long,var approved:String?=null,var denied:Boolean=false)
    private data class Device(val id:String,val name:String,val tokenHash:String,var lastSeen:Long)
    private var lease:Lease?=null
    private var pendingGoal:PendingGoal?=null
    private var pairCode:String?=null; private var pairExpires=0L; private var pairFailures=0; private var pairCooldownUntil=0L
    private val pairRequests=LinkedHashMap<String,PairRequest>()
    private val devices=LinkedHashMap<String,Device>()
    private val events=ArrayDeque<JsonObject>()
    private val rates=HashMap<String,Pair<Long,Int>>()
    private val random=SecureRandom()
    private var lastFaults:String?=null
    var storageError=false; private set

    init {
        val file=dataDir?.let { File(it,"faults.json") }
        if(file!=null && file.exists()) {
            try {
                val arr=com.google.gson.JsonParser.parseString(file.readText()).asJsonObject["faults"].asJsonArray
                require(arr.size()<=5)
                arr.forEach { val f=it.asString; require(f in NavigationLoop.FAULTS); nav.injectFault(f) }
            } catch(e:Exception) { storageError=true; nav.stop("故障记录损坏，需维护后启动") }
        }
    }

    // ---------- identity ----------
    data class Identity(val role:Role,val key:String,val deviceId:String?=null)
    @Synchronized fun identify(token:String?):Identity? {
        if(token==null || !token.matches(Credentials.HEX64)) return null
        if(same(token,credentials.controller)) return Identity(Role.CONTROLLER,"controller")
        if(same(token,credentials.observer)) return Identity(Role.OBSERVER,"observer")
        if(same(token,credentials.assistant)) return Identity(Role.ASSISTANT,"assistant")
        val h=hash(token)
        val d=devices.values.firstOrNull { same(it.tokenHash,h) } ?: return null
        d.lastSeen=runtime.nowMs()
        return Identity(Role.REMOTE,"device:"+d.id,d.id)
    }
    private fun same(a:String,b:String)=MessageDigest.isEqual(a.toByteArray(),b.toByteArray())
    private fun hash(t:String)=MessageDigest.getInstance("SHA-256").digest(t.toByteArray()).joinToString("") { "%02x".format(it.toInt() and 255) }

    /** Per-identity requests per second; the assistant stop never consumes or waits for budget. */
    @Synchronized fun rateLimit(key:String,limit:Int) {
        val now=runtime.nowMs(); val r=rates[key]
        if(r==null || now-r.first>1000) rates[key]=now to 1
        else if(r.second+1>limit) throw AuthorityError(429,"请求过于频繁") else rates[key]=r.first to r.second+1
    }

    // ---------- housekeeping ----------
    private fun check():Long {
        val now=runtime.nowMs()
        lease?.let { if(now>=it.expires) { nav.stop("控制租约已过期（${if(it.role==Role.REMOTE) "手机" else "控制端"}失联或停止续期），保持锁停"); lease=null; pendingGoal=null; log("lease-expired","控制端失联，服务锁停") } }
        pendingGoal?.let { if(now>=it.expires || it.revision!=nav.mapRevision) pendingGoal=null }
        if(pairCode!=null && now>=pairExpires) pairCode=null
        pairRequests.values.removeIf { now-it.created>120_000 }
        return now
    }
    private fun log(type:String,message:String) {
        events.addLast(JsonObject().apply { addProperty("atMs",runtime.nowMs()); addProperty("type",type); addProperty("message",message) })
        while(events.size>200) events.removeFirst()
    }
    private fun checkpoint() {
        val dir=dataDir ?: return
        val faults=nav.snapshot(runtime.nowMs()).faults
        val text=JsonObject().apply { add("faults",JsonArray().apply { faults.forEach { add(it) } }) }.toString()
        if(text==lastFaults) return
        try {
            val tmp=File(dir,"faults.json.tmp"); tmp.writeText(text)
            check(tmp.renameTo(File(dir,"faults.json")) || run { File(dir,"faults.json").delete(); tmp.renameTo(File(dir,"faults.json")) })
            lastFaults=text
        } catch(e:Exception) { storageError=true; nav.stop("故障记录保存失败，拒绝继续运动"); lease=null; throw AuthorityError(503,"故障记录保存失败，请维护存储") }
    }

    /** Called by the runtime's control thread after each navigation tick. */
    @Synchronized fun afterTick() { check() }

    // ---------- control lease ----------
    @Synchronized fun acquire(id:Identity,body:JsonObject):JsonObject {
        if(id.role!=Role.CONTROLLER && id.role!=Role.REMOTE) throw AuthorityError(403,"该身份不能申请控制")
        exact(body,setOf("owner"))
        val owner=body["owner"].str()
        if(owner.isBlank() || owner.length>40 || owner.any { it.isISOControl() }) throw AuthorityError(422,"控制端名称须为1至40字符")
        val now=check()
        if(lease!=null) throw AuthorityError(409,"已有控制者，请等待释放或到期")
        nav.stop("新控制租约已建立，仍需人工清锁和规划")
        val ttl=if(id.role==Role.REMOTE) remoteLeaseMs else localLeaseMs
        val l=Lease(uuid(),owner.trim(),id.role,id.deviceId,ttl,now+ttl,0); lease=l
        log("lease","${if(id.role==Role.REMOTE) "手机" else "控制端"}已建立控制租约，未授权运动")
        return JsonObject().apply { addProperty("bootId",bootId); addProperty("leaseId",l.id); addProperty("nextSequence",1); addProperty("ttlMs",ttl) }
    }

    @Synchronized fun command(id:Identity,body:JsonObject):JsonObject {
        if(id.role!=Role.CONTROLLER && id.role!=Role.REMOTE) throw AuthorityError(403,"该身份不能控制")
        exact(body,setOf("bootId","leaseId","sequence","action","args"),setOf("bootId","leaseId","sequence","action"))
        val now=check()
        val l=lease
        if(body["bootId"].str()!=bootId || l==null || body["leaseId"].str()!=l.id || l.role!=id.role || l.deviceId!=id.deviceId) throw AuthorityError(409,"控制会话已失效，请重新申请")
        val seq=body["sequence"].let { if(it.isJsonPrimitive && it.asJsonPrimitive.isNumber) it.asDouble else -1.0 }
        if(seq!=Math.floor(seq) || seq<=l.sequence || seq<=0 || seq>9.007199254740991E15) throw AuthorityError(409,"命令序号重复或乱序")
        l.sequence=seq.toLong()
        val action=body["action"].str()
        val args=body["args"]?.let { if(it.isJsonArray) it.asJsonArray else throw AuthorityError(422,"args必须为数组") } ?: JsonArray()
        fun noArgs() { if(args.size()!=0) throw AuthorityError(422,"该操作不接受参数") }
        val controllerOnly=setOf("openPairing","approvePairing","denyPairing","revokeDevice")
        if(action in controllerOnly && id.role!=Role.CONTROLLER) throw AuthorityError(403,"只有车上平板可以管理配对")
        if((action=="clearFaults" || action=="start" || action=="startManual" || action=="startFollow") && storageError) throw AuthorityError(409,"存储故障，保持锁停")
        var extra:JsonObject?=null
        when(action) {
            "heartbeat" -> { noArgs(); l.expires=now+l.ttlMs }
            "release" -> { noArgs(); nav.stop("控制端主动释放"); lease=null }
            "stop" -> { noArgs(); nav.stop() }
            "clearFaults" -> { noArgs(); nav.clearFaults() }
            "plan" -> { noArgs(); schedulePlan(now) }
            "start" -> {
                // A phone must send an explicit slide confirmation; the MCU still checks key switch and e-stop.
                if(id.role==Role.REMOTE) { if(args.size()!=1 || args[0].str()!="slide-confirmed") throw AuthorityError(422,"手机启动需要滑动确认") } else noArgs()
                nav.start(now)
            }
            "startManual" -> { noArgs(); nav.startManual(now) }
            "startFollow" -> { noArgs(); nav.startFollow(now) }
            "confirmObstacleGone" -> { noArgs(); if(!nav.confirmObstacleGone(now)) throw AuthorityError(409,nav.reason) }
            "manualDrive" -> {
                if(args.size() !in 2..3) throw AuthorityError(422,"手动指令应为 [前后速度, 角速度, 可选横移速度]")
                nav.manualInput(args[0].num(),args[1].num(),now,if(args.size()==3) args[2].num() else 0.0); l.expires=now+l.ttlMs
            }
            "pause" -> { noArgs(); nav.pause() }
            "selectTarget" -> {
                if(args.size() !in 1..2) throw AuthorityError(422,"目标应为坐标及可选朝向")
                val p=args[0].point() ?: run { nav.stop("无效目标命令"); throw AuthorityError(422,"目标应为两个有限坐标") }
                nav.selectTarget(p,if(args.size()==2) args[1].num() else null)
            }
            "addObstacle" -> {
                if(args.size()!=1 || !args[0].isJsonArray) throw AuthorityError(422,"障碍应为多边形顶点数组")
                val poly=args[0].asJsonArray.map { it.point() ?: throw AuthorityError(422,"障碍顶点无效") }
                if(poly.size !in 3..64) throw AuthorityError(422,"障碍顶点数须为3至64")
                if(!nav.addObstacle(poly)) throw AuthorityError(422,nav.reason)
                pendingGoal=null
                if(nav.target!=null && nav.state!=NavState.LOCKED) schedulePlan(now)
            }
            "removeObstacle" -> {
                noArgs()
                if(!nav.removeLastOperatorObstacle()) throw AuthorityError(409,nav.reason)
                pendingGoal=null
                if(nav.target!=null && nav.state!=NavState.LOCKED) schedulePlan(now)
            }
            "injectFault","resolveFault" -> {
                if(!runtime.simulation) throw AuthorityError(403,"实车模式不允许注入故障")
                val type=if(args.size()==1) args[0].str() else ""
                if(type !in NavigationLoop.FAULTS) { if(action=="injectFault") nav.stop("无效故障命令，保守锁停"); throw AuthorityError(422,"未知故障类型") }
                if(action=="injectFault") nav.injectFault(type) else nav.resolveFault(type)
            }
            "acceptGoal" -> {
                val g=pendingGoal
                if(args.size()!=1 || g==null || args[0].str()!=g.id || g.revision!=nav.mapRevision) throw AuthorityError(409,"目标提案已失效")
                if(nav.state !in setOf(NavState.IDLE,NavState.READY,NavState.PAUSED,NavState.ARRIVED)) throw AuthorityError(409,"须先人工清锁并停止当前导航")
                pendingGoal=null
                nav.selectTarget(g.target)
                if(!schedulePlan(now)) { checkpoint(); throw AuthorityError(409,"提案未能开始规划；未启动：${nav.reason}") }
            }
            "openPairing" -> {
                noArgs()
                if(now<pairCooldownUntil) throw AuthorityError(429,"配对尝试过多，请稍后再开放配对")
                pairCode=(0 until 6).map { random.nextInt(10) }.joinToString(""); pairExpires=now+60_000; pairFailures=0
                extra=JsonObject().apply { addProperty("pairCode",pairCode); addProperty("expiresInMs",60_000) }
                log("pairing","已开放手机配对 60 秒")
            }
            "approvePairing","denyPairing" -> {
                val r=pairRequests[if(args.size()==1) args[0].str() else ""] ?: throw AuthorityError(404,"配对请求不存在或已过期")
                if(r.approved!=null || r.denied) throw AuthorityError(409,"配对请求已处理")
                if(action=="denyPairing") { r.denied=true; log("pairing","已拒绝手机 ${r.device}") }
                else {
                    val token=Credentials.newToken(); val d=Device(uuid(),r.device,hash(token),now)
                    devices[d.id]=d; r.approved=token; pairCode=null; log("pairing","已允许手机 ${r.device}")
                }
            }
            "revokeDevice" -> {
                val d=devices.remove(if(args.size()==1) args[0].str() else "") ?: throw AuthorityError(404,"设备不存在")
                if(lease?.deviceId==d.id) { nav.stop("已撤销正在控制的手机"); lease=null }
                log("pairing","已撤销手机 ${d.name}")
            }
            else -> throw AuthorityError(422,"不允许的控制操作")
        }
        if(action=="release" || action=="stop" || action=="injectFault") pendingGoal=null
        checkpoint()
        if(action!="heartbeat" && action!="manualDrive") log("control","$action：${nav.state}")
        return state(id).also { if(extra!=null) it.add("result",extra) }
    }

    /** Any control surface (tablet or paired phone) may lock-stop at any time, without holding the lease. */
    @Synchronized fun softStop(id:Identity,body:JsonObject):JsonObject {
        if(id.role!=Role.CONTROLLER && id.role!=Role.REMOTE) throw AuthorityError(403,"该身份不能锁停")
        exact(body,emptySet())
        check(); pendingGoal=null; lease=null
        nav.stop(if(id.role==Role.REMOTE) "手机请求软件锁停；不是实体急停" else "控制端软件锁停；不是实体急停")
        try { checkpoint() } catch(_:AuthorityError) {}
        log("stop","软件锁停并撤销控制租约")
        return state(id)
    }

    /** Start planning off the lock; the result is applied later under the lock (ignored if stale). */
    private fun schedulePlan(now:Long):Boolean {
        val job=nav.beginPlan(null,now) ?: return false
        planExecutor(Runnable {
            val result=try { job.run() } catch(e:Exception) { PathPlan(emptyList(),"规划异常") }
            synchronized(this) { if(nav.finishPlan(job,result)) log("plan","路径已就绪") }
        })
        return true
    }

    // ---------- pairing (unauthenticated, globally rate limited by the transport) ----------
    @Synchronized fun pairRequest(body:JsonObject):JsonObject {
        exact(body,setOf("code","device"))
        val now=check()
        val device=body["device"].str().trim()
        if(device.isEmpty() || device.length>40 || device.any { it.isISOControl() }) throw AuthorityError(422,"设备名称须为1至40字符")
        if(now<pairCooldownUntil) throw AuthorityError(429,"配对尝试过多，请稍后再试")
        val code=pairCode
        if(code==null || !same(body["code"].str(),code)) {
            if(code!=null && ++pairFailures>=5) { pairCode=null; pairCooldownUntil=now+60_000; log("pairing","配对码错误次数过多，已作废") }
            throw AuthorityError(403,"配对码无效或已过期")
        }
        if(pairRequests.size>=8) throw AuthorityError(429,"待处理的配对请求过多")
        val r=PairRequest(uuid(),device,now); pairRequests[r.id]=r
        log("pairing","手机 $device 请求配对，等待平板允许")
        return JsonObject().apply { addProperty("requestId",r.id) }
    }
    /** The issued token is delivered exactly once, then forgotten (only its hash is kept). */
    @Synchronized fun pairStatus(body:JsonObject):JsonObject {
        exact(body,setOf("requestId"))
        check()
        val r=pairRequests[body["requestId"].str()] ?: throw AuthorityError(404,"配对请求不存在或已过期")
        return JsonObject().apply {
            when {
                r.denied -> { addProperty("status","denied"); pairRequests.remove(r.id) }
                r.approved!=null -> { addProperty("status","approved"); addProperty("token",r.approved); pairRequests.remove(r.id) }
                else -> addProperty("status","pending")
            }
        }
    }

    // ---------- assistant (contract of tools/nav_client.py) ----------
    @Synchronized fun assistantState():JsonObject {
        val now=check(); val s=nav.snapshot(now)
        return JsonObject().apply {
            addProperty("bootId",bootId); addProperty("configRevision",nav.mapRevision)
            addProperty("simulationOnly",runtime.simulation); addProperty("hardwareEnabled",!runtime.simulation)
            // Assistant contract (tools/nav_client.py): STARTING counts as moving, PLANNING as idle.
            addProperty("state",when(s.state) { NavState.STARTING -> "RUNNING"; NavState.PLANNING -> "IDLE"; else -> s.state.name })
            addProperty("reason",s.reason)
            add("pose",s.pose?.let { pose(it) } ?: JsonNull.INSTANCE)
            add("target",s.target?.let { pt(it) } ?: JsonNull.INSTANCE)
            add("pendingGoal",goalView(now))
        }
    }
    @Synchronized fun proposeGoal(body:JsonObject):JsonObject {
        exact(body,setOf("bootId","configRevision","target"))
        val now=check()
        if(storageError) throw AuthorityError(409,"存储未就绪")
        if(body["bootId"].str()!=bootId || body["configRevision"].num()!=nav.mapRevision.toDouble()) throw AuthorityError(409,"目标提案版本已失效")
        val t=body["target"].point() ?: throw AuthorityError(422,"目标须为有限坐标")
        val field=DistanceField(nav.map)
        if(field.clearance(t)<nav.config.robot.halfWidth) throw AuthorityError(422,"目标须位于地图内且周围有停车空间")
        pendingGoal=PendingGoal(uuid(),t,nav.mapRevision,now+30_000)
        log("goal-proposed","收到助手目标提案，等待人工采纳；未授权运动")
        return assistantState()
    }
    @Synchronized fun assistantStop():JsonObject {
        pendingGoal=null; lease=null
        nav.stop("助手请求软件锁停；不是实体急停")
        try { checkpoint() } catch(_:AuthorityError) {}
        log("assistant-stop","助手软件锁停并撤销控制租约")
        return assistantState()
    }
    fun capabilities(role:Role):JsonObject = JsonObject().apply {
        addProperty("apiVersion","1.1"); addProperty("mode",if(runtime.simulation) "network-simulation" else "hardware")
        addProperty("hardwareEnabled",!runtime.simulation); addProperty("role",role.name.lowercase())
        add("operations",JsonArray().apply { when(role) {
            Role.ASSISTANT -> listOf("get_navigation_state","propose_navigation_goal","stop_navigation")
            Role.OBSERVER -> listOf("read_state","read_map")
            else -> listOf("read_state","read_map","acquire_control","control")
        }.forEach { add(it) } })
        add("units",JsonObject().apply { addProperty("position","m"); addProperty("angle","rad"); addProperty("duration","ms") })
        add("limits",JsonObject().apply { addProperty("proposalTtlMs",30000); addProperty("controlLeaseMs",localLeaseMs) })
        addProperty("requiresHumanApproval",true)
    }

    // ---------- views ----------
    private fun goalView(now:Long):JsonElement = pendingGoal?.let { g -> JsonObject().apply {
        addProperty("id",g.id); addProperty("bootId",bootId); addProperty("configRevision",g.revision)
        add("target",pt(g.target)); addProperty("remainingMs",maxOf(0L,g.expires-now))
    } } ?: JsonNull.INSTANCE

    @Synchronized fun state(id:Identity):JsonObject {
        val now=check(); val s=nav.snapshot(now)
        return JsonObject().apply {
            addProperty("bootId",bootId); addProperty("mode",if(runtime.simulation) "network-simulation" else "hardware")
            addProperty("hardwareEnabled",!runtime.simulation); addProperty("mapRevision",nav.mapRevision)
            addProperty("storageError",storageError)
            add("nav",JsonObject().apply {
                addProperty("state",s.state.name); addProperty("reason",s.reason); addProperty("manual",s.manual)
                addProperty("follow",s.follow); add("followTarget",s.followTarget?.let { pt(it) } ?: JsonNull.INSTANCE)
                if(s.slipRatio!=null) addProperty("slipRatio",s.slipRatio) else add("slipRatio",JsonNull.INSTANCE)
                add("pose",s.pose?.let { pose(it) } ?: JsonNull.INSTANCE)
                add("target",s.target?.let { pt(it) } ?: JsonNull.INSTANCE)
                if(s.targetYaw!=null) addProperty("targetYaw",s.targetYaw) else add("targetYaw",JsonNull.INSTANCE)
                add("path",JsonArray().apply { s.path.forEach { add(pt(it.position)) } })
                add("command",JsonObject().apply { addProperty("linear",s.command.linearMps); addProperty("angular",s.command.angularRadps); addProperty("lateral",s.command.lateralMps) })
                add("faults",JsonArray().apply { s.faults.forEach { add(it) } })
                if(s.minClearanceM!=null && s.minClearanceM.isFinite()) addProperty("minClearanceM",s.minClearanceM) else add("minClearanceM",JsonNull.INSTANCE)
                add("blockingPoints",JsonArray().apply { s.blockingPoints.take(200).forEach { add(pt(it)) } })
                if(s.localization!=null) addProperty("localization",s.localization) else add("localization",JsonNull.INSTANCE)
                add("mcu",JsonObject().apply {
                    addProperty("fresh",s.statusFresh)
                    if(s.mcuState!=null) addProperty("state",s.mcuState) else add("state",JsonNull.INSTANCE)
                    val f=s.mcuFlags ?: 0
                    addProperty("remoteStartKey",f and StatusFrame.FLAG_REMOTE_START_KEY!=0)
                    addProperty("estopOnline",f and StatusFrame.FLAG_ESTOP_RX_ONLINE!=0)
                    addProperty("estopReleased",f and StatusFrame.FLAG_ESTOP_RELEASED!=0)
                    addProperty("halReady",f and StatusFrame.FLAG_HAL_READY!=0)
                })
            })
            add("lease",lease?.let { l -> JsonObject().apply {
                addProperty("owner",l.owner); addProperty("role",l.role.name.lowercase()); addProperty("remainingMs",maxOf(0L,l.expires-now))
                addProperty("yours",l.role==id.role && l.deviceId==id.deviceId)
            } } ?: JsonNull.INSTANCE)
            add("pendingGoal",goalView(now))
            add("you",JsonObject().apply { addProperty("role",id.role.name.lowercase()); if(id.deviceId!=null) addProperty("deviceId",id.deviceId) })
            if(id.role==Role.CONTROLLER) {
                add("pairing",JsonObject().apply {
                    if(pairCode!=null) { addProperty("code",pairCode); addProperty("remainingMs",maxOf(0L,pairExpires-now)) }
                    add("requests",JsonArray().apply { pairRequests.values.filter { it.approved==null && !it.denied }.forEach { r ->
                        add(JsonObject().apply { addProperty("id",r.id); addProperty("device",r.device) }) } })
                })
                add("devices",JsonArray().apply { devices.values.forEach { d -> add(JsonObject().apply {
                    addProperty("id",d.id); addProperty("name",d.name); addProperty("lastSeenAgoMs",now-d.lastSeen) }) } })
            }
        }
    }
    @Synchronized fun mapView():JsonObject {
        val m=nav.map; val r=nav.config.robot
        return JsonObject().apply {
            addProperty("revision",nav.mapRevision); addProperty("mapId",m.mapId)
            add("boundary",JsonArray().apply { m.boundary.forEach { add(pt(it)) } })
            add("obstacles",JsonArray().apply { m.obstacles.forEach { o -> add(JsonArray().apply { o.forEach { add(pt(it)) } }) } })
            add("tags",JsonArray().apply { m.tags.forEach { t -> add(JsonObject().apply { addProperty("id",t.id); add("position",pt(Vec2(t.x,t.y))) }) } })
            add("robot",JsonObject().apply {
                addProperty("lengthM",r.lengthM); addProperty("widthM",r.widthM); addProperty("axleFromRearM",r.axleFromRearM)
                addProperty("envelopeRadiusM",r.envelopeRadiusM)
            })
            addProperty("manualEnabled",nav.config.manualEnabled)
            addProperty("followEnabled",nav.config.follow.enabled); addProperty("followTagId",nav.config.follow.tagId)
            addProperty("operatorObstacles",m.obstacles.size-nav.baseObstacleCount)
        }
    }
    @Synchronized fun logs():JsonObject = JsonObject().apply { add("logs",JsonArray().apply { events.forEach { add(it) } }) }
    @Synchronized fun shutdown() { pendingGoal=null; lease=null; nav.stop("服务正在关闭") }

    private fun pose(p:Pose2)=JsonObject().apply { addProperty("x",p.x); addProperty("y",p.y); addProperty("yaw",p.yaw) }
    private fun pt(p:Vec2)=JsonArray().apply { add(p.x); add(p.y) }
    private fun exact(o:JsonObject,keys:Set<String>,required:Set<String> = keys) {
        if(o.keySet().any { it !in keys } || required.any { !o.has(it) }) throw AuthorityError(422,"请求字段缺失或包含未知字段")
    }
    private fun JsonElement?.str():String = if(this!=null && isJsonPrimitive && asJsonPrimitive.isString) asString else throw AuthorityError(422,"字段应为字符串")
    private fun JsonElement?.num():Double = if(this!=null && isJsonPrimitive && asJsonPrimitive.isNumber && asDouble.isFinite()) asDouble else throw AuthorityError(422,"字段应为有限数字")
    private fun JsonElement.point():Vec2? {
        if(!isJsonArray || asJsonArray.size()!=2) return null
        val a=asJsonArray
        if(!a.all { it.isJsonPrimitive && it.asJsonPrimitive.isNumber && it.asDouble.isFinite() && kotlin.math.abs(it.asDouble)<=1000 }) return null
        return Vec2(a[0].asDouble,a[1].asDouble)
    }
}
