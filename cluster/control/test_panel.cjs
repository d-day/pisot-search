// Offline smoke test. Run with Node from the control directory.
const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs')
const page=fs.readFileSync(fs.existsSync('control.html')?'control.html':'../../docs/control.html','utf8')
const parts=page.match(/<script>([\s\S]*?)<\/script>/)
const elements={},requests=[]
function element(){
  return {style:{},append(){},replaceChildren(){},querySelector(){return element()}}
}
const byId=k=>elements[k]??=element()
let pending=null,callback
const state={nodes:{GCP:{mode:'observe',spent:1,cap:12}},view:{},limit:36,log:[],
  published:Date.now()/1000,ticket:'a'.repeat(32),enabled:true}
const ctx={document:{getElementById:byId,createElement:element},
  localStorage:{getItem(){},setItem(k,v){assert(!v.includes('token'))}},
  setInterval(){},confirm:()=>true,google:{accounts:{oauth2:{
    initTokenClient(o){callback=o.callback;return {requestAccessToken(){}}}
  }}},fetch:async(url,opts)=>{
    requests.push(url)
    assert.equal(opts.headers.Authorization,'Bearer token')
    assert(url.startsWith('https://storage.googleapis.com/'))
    if(opts.method==='POST'){
      pending=JSON.parse(opts.body)
      assert(url.includes('ifGenerationMatch=0'))
    }
    return {ok:true,json:async()=>state}
  }}
ctx.window=ctx
vm.runInNewContext(parts[1],ctx)
async function test(){
  byId('client').value='123.apps.googleusercontent.com'
  byId('bucket').value='pisot-queue-'+'1'.repeat(24)
  byId('connect').onclick()
  callback({access_token:'token'})
  await new Promise(setImmediate)
  assert.equal(byId('fleet').hidden,false)
  assert.equal(byId('budget').textContent,'$1.00 / $36.00')
  await byId('stop').onclick()
  await new Promise(setImmediate)
  assert.equal(pending.op,'stop-all')
  assert.equal(pending.ticket,state.ticket)
  state.receipt={ticket:state.ticket,status:'Processed'}
  state.ticket='b'.repeat(32)
  await ctx.refresh()
  assert.equal(byId('notice').textContent,'Processed')
  console.log('Panel smoke test passed')
}
test().catch(e=>{console.error(e);process.exitCode=1})
