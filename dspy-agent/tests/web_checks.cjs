// Unit-check DOM construction without opening a browser or calling the API.
const fs=require('fs'),vm=require('vm'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../app/static/chat.html'),'utf8');
const script=html.split('<script>')[1].split('</script>')[0];
new vm.Script(script);
class Element{constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.events={};}setAttribute(k,v){this[k]=v;}append(...nodes){this.children.push(...nodes);}addEventListener(k,f){this.events[k]=f;}}
let calls=[],opened=0;
const ctx={document:{createElement:t=>new Element(t),createElementNS:(_,t)=>new Element(t)},send:(payload,label)=>calls.push({payload,label}),busy:false,$:()=>({showModal:()=>opened++})};
vm.createContext(ctx);
vm.runInContext(script.slice(script.indexOf('const buttonIcons='),script.indexOf('function update(data)')),ctx);
for(const data of ['consent=yes','consent=no','confirm=INC-1:3','edit=INC-1:3','people_confirm=yes:INC-1:3','request_help=food:INC-1:3','incident_focus=1:message','contact_name=yes:INC-1:3']){
 const b=ctx.quickButton({label:'ตัวเลือก',data});b.events.click();
 if(calls.at(-1).payload.postback!==data)throw new Error('Postback changed');
}
const pin=ctx.quickButton({type:'location',label:'แชร์ตำแหน่ง'});pin.events.click();
if(opened!==1||pin.dataset.tone!=='location')throw new Error('Location broken');
ctx.busy=true;const before=calls.length;ctx.quickButton({label:'ยืนยัน',data:'confirm=x'}).events.click();
if(calls.length!==before)throw new Error('Duplicate click not prevented');
console.log('PASS: JS syntax, 8 postback actions, location button, busy guard');
