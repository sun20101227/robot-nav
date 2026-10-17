# 点餐叫号 API v1

独立Python标准库服务，默认127.0.0.1:8780，不接支付/机器人。金额整数分。JSON UTF8，同源，所有POST/PUT要求X-Order-Request:1；非公开接口Authorization:Bearer <64位hex token>。角色staff/kitchen/admin各独立token，admin包含全部权限。令牌仅页面内存，不进localStorage/URL。错误{error,details?}，400/401/403/409/422/503。默认演示菜单明确非正式价格。

## 数据与公开接口
GET /api/menu -> {revision:1,items:[{id,name,category,priceCents,available,version}]}。无上架商品过滤，available=false显示售罄。菜单id UUID，名称<=60，分类<=30，价格0..1000000分。
GET /api/board -> {serverTime:unixMs,revision:整数,waiting:[{number:'001',createdAt:unixMs}],preparing:[...],ready:[...]} 仅活动餐号/时间，无orderID、明细备注、凭据。poll约2s，断网提示数据过期，不自动假更新。
GET /api/session（鉴权）->{role}。

## 点餐员/管理员
POST /api/orders body {requestId:UUID,items:[{menuId:UUID,quantity:1..99}],note:字符串<=300} -> {order, replayed:boolean}。items 1..50不重复，服务端价格快照；requestId重试同一payload返回同一订单，同键不同payload409。角色staff/admin共用下单键空间，key非秘密，不提供公开按key查询。
order={id:UUID,number:'001',status:'WAITING'|'PREPARING'|'READY'|'COLLECTED'|'CANCELLED',version:1,createdAt:unixMs,updatedAt:unixMs,totalCents:整数,note,items:[{menuId,name,priceCents,quantity}],cancelReason:null|string}。

## 厨房/管理员
GET /api/orders?scope=active|history&limit=50&offset=0&q=查询 -> {orders:[order],total}；scope默认active，limit<=100，offset<=1000000；q<=100匹配餐号或订单ID，不模糊泄漏其它字段。history仅admin，active kitchen/admin。
POST /api/orders/{id}/status body {version:整数,status:'PREPARING'|'READY'|'COLLECTED'|'CANCELLED',reason:字符串(取消必填1..200，其它省略)} -> {order}。
只允许WAITING->PREPARING->READY->COLLECTED；任意活动状态->CANCELLED。终态不可恢复，旧version409。界面需明确确认取消/取餐，不提供直接删除历史按钮。

## 管理员
GET /api/settings -> {numberMin:1,numberMax:999,recycleDelaySeconds:300,version:1}
PUT /api/settings body完整上述四字段 -> settings。1<=min<=max<=999，delay 0..86400；有活动订单/仍冷却号码时不得缩小到排除占号；更改delay只影响未来完成的订单。
POST /api/menu body {name,category,priceCents,available} -> {item}
PUT /api/menu/{id} body {name,category,priceCents,available,version} -> {item}。
GET /api/audit?limit=50&offset=0 -> {events:[{id,at,actor,action,orderId:null|UUID,details:object}],total}。无token，actor为角色。

## 号码与幂等
BEGIN IMMEDIATE中循环分配空闲号，活动和冷却都占号；COLLECTED/CANCELLED后固定releaseAt=提交时刻+配置delay，冷却过期时下次分配释放。0延迟也只有终态后可回收，不修改历史UUID。时钟倒退以数据库lastClock为下界（回拨期间冷却保守延长），重启继续保留订单/审计/幂等键。没有空号503，不重复发号。状态变更更新board revision；顾客屏每次重新读取三栏，不靠号自行推断历史。

## 前端文件归属（只UI工作者）
orders/public/index.html（点餐）/kitchen.html/board.html/admin.html/styles.css/app.js。一个共享app.js按body data-page工作，所有动态文本textContent不innerHTML。不用CDN外部图片。小新Pad/手机/鼠标键盘可用，绝不声称原系统Switch支持。
设计：原创“拾味餐台”，深墨字+暖白底+金黄色动作强调，叫号屏三栏数字大，厨房按状态卡片，后台完整菜单CRUD/状态历史/设置与审计；不复制麦当劳logo。CSS仅外部、JS仅外部，CSP self。
提交前显示完整明细/合计和“线下收款，本系统未收款”；提交中禁重复，失败保留requestId和payload，仅“重试同一订单”，未知结果不能换新key创建。成功清购物车并显示UUID/时间/号；新订单显式重建请求。断线UI不清除现有草稿/成功订单。
不启动服务器，不改后端/docs/tests，完成node --check后停止写入交总控浏览器验收。
