// Entries are keyed independently of the printing so the same card can have multiple artworks.
(() => {
"use strict";
const base=document.getElementById("catalogue").dataset.url;
const statuses=["Owned","Proxy","Wish list"];
const finishes=["Regular","Foil","Etched"];
const decks=Object.create(null), sets=Object.create(null), rules=Object.create(null);
const byID=new Map(),lots=new Map();
let binders=[],revision=0,undo=null,busy=false,artwork={};
async function loadArtwork(){
  artwork=(await api(base+"/artwork")).artwork;
}
const palette=["#69a2ff","#c199fd","#60cfa9","#ffaf67","#899bb5","#ed84ab"];
const fold=x=>String(x).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[’']/g,"").trim();
const words=q=>fold(q).split(/\s+/).filter(Boolean);
const used=l=>Object.values(l.assign).reduce((a,b)=>a+b,0);
const free=l=>l.status===2?0:l.qty-used(l);
const includesUpgrades=binder=>binders[binder]?.includeInUpgrades!==false;
const available=l=>includesUpgrades(l.binder)?free(l):0;
const slug=tags=>[...new Map(tags.map(x=>x.trim()).filter(Boolean).map(x=>[fold(x),x])).values()];

const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
async function api(url,body){
  const response=await fetch(url,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{cache:"no-store"});
  const data=await response.json().catch(()=>null);
  if(!response.ok||!data?.ok)throw Error(data?.message||"Could not reach the catalogue. Try again.");
  return data;
}
function register(cards){
  for(const [uid,oracle,name,code,no,rarity,type,cost,mana_value,identity,setName,icon,description,digital] of cards){
    let colors="";
    try{colors=JSON.parse(identity||"[]").join("");}catch{}
    const set=setName||code||"Unknown set",card_name=name||"Printing unavailable",type_line=type||"";
    const text=fold([card_name,code,'#'+no,code+no,set,type_line].join(' '));
    byID.set(uid,{uid,oracle:oracle||uid,card_name,code:code||"",no:no||"",rarity:rarity||"",type_line,
      cost:cost||"",mana_value,digital:!!digital,colors,color_identity_json:[...colors],set,icon,text});
    if(code)sets[code]=[set,icon];
    rules[oracle||uid]=description;
  }
}
async function load(){
  const data=await api(base+"/state");
  Object.assign(decks,data.decks);
  binders=data.binders;revision=data.revision;
  register(data.cards);
  for(const [id,uid,qty,status,finish,binder,tags,order,assign] of data.rows)
    lots.set(id,{id,uid,qty,status,finish,binder,tags,order,assign});
}
async function commit(changes,label,nextBinders=binders){
  if(busy)throw Error("Wait for the current edit to finish.");
  busy=true;
  try{
    const data=await api(base+"/change",{revision,binders:nextBinders,changes:Object.fromEntries(changes)});
    const before={label,binders,rows:changes.map(([id])=>[id,lots.get(id)||null])};
    register(data.cards);
    for(const [id,entry] of changes){
      if(!entry){lots.delete(id);continue;}
      const {splitFrom,...next}=entry;
      next.order=data.positions[id]??entry.order;
      lots.set(id,next);
    }
    revision=data.revision;binders=nextBinders;undo=before;
  }finally{busy=false;}
}
async function revert(){
  if(!undo)return;
  await commit(undo.rows,"Undo",undo.binders);
  undo=null;
}
function switched(data){
  register(data.cards);
  const entry=lots.get(data.entry);
  lots.set(data.entry,{...entry,uid:data.uid});
  revision=data.revision;undo=null;
}
function summary(){
  const counts={all:0,owned:0,proxy:0,wish:0,upgrades:0,decks:0};
  const locations=new Map(),tags=new Map();
  for(const l of lots.values()){
    counts.all+=l.qty;
    counts[["owned","proxy","wish"][l.status]]+=l.qty;
    counts.upgrades+=available(l);
    counts.decks+=used(l);
    if(l.status!==2)locations.set(l.binder,(locations.get(l.binder)||0)+l.qty);
    for(const tag of l.tags)tags.set(tag,(tags.get(tag)||0)+l.qty);
  }
  return {counts,locations,tags};
}
function match(l,scope,id) {
  switch(scope){
    case "owned":return l.status===0;
    case "proxy":return l.status===1;
    case "wish":return l.status===2;
    case "upgrades":return available(l)>0;
    case "decks":return used(l)>0;
    case "deck":return !!l.assign[id];
    case "binder":return l.binder===+id && l.status!==2;
    default:return true;
  }
}
// Same collation as card_sorting.js, allocated once for a large list.
const alphabetical=new Intl.Collator(undefined,{numeric:true,sensitivity:"base"});
// Same color choices as the Current Set filters, using the cached identity.
function matchesColors(p,values){
  const multi=p.colors.length>1, land=p.type_line.includes("Land");
  if(values.includes("land")&&land)return true;
  if(!p.colors.length)return !land&&values.includes("colorless");
  if(!multi)return values.includes(p.colors);
  if(values.includes("multi_any"))return true;
  const picked=values.filter(v=>v.length===1);
  if(values.includes("multi_has_selected")&&(!picked.length||picked.some(v=>p.colors.includes(v))))return true;
  return values.includes("multi_selected")&&(!picked.length||p.color_identity_json.every(v=>picked.includes(v)));
}
const manaTests={"=":(x,y)=>x===y,"<=":(x,y)=>x<=y,">=":(x,y)=>x>=y,"<":(x,y)=>x<y,">":(x,y)=>x>y};
function results({scope,id,filters,q,sort}){
  const terms=words(q);
  const codes=filters.set?.toUpperCase().split(",").map(s=>s.trim()).filter(Boolean);
  const manaTest=filters.mana!==""&&filters.mana!=null?manaTests[filters.operator||"="]:null;
  const quantities=new Map();
  if(filters.duplicates){
    for(const l of lots.values()){
      const key=byID.get(l.uid).oracle;
      if(l.status!==2)quantities.set(key,(quantities.get(key)||0)+l.qty);
    }
  }
  const out=[];
  for(const l of lots.values()){
    if(!match(l,scope,id))continue;
    const p=byID.get(l.uid);
    if(filters.tags.length&&!filters.tags.some(t=>l.tags.includes(t)))continue;
    if(filters.excluded?.some(t=>l.tags.includes(t)))continue;
    if(filters.status && statuses[l.status]!==filters.status)continue;
    if(filters.digital && p.digital!==(filters.digital==="only"))continue;
    if(filters.duplicates&&(l.status===2||!(quantities.get(p.oracle)>1)))continue;
    if(manaTest&&(p.mana_value==null||!manaTest(+p.mana_value,+filters.mana)))continue;
    if(filters.alternate){
      const kind=artwork[l.id];
      if(filters.alternate==="yes"?!kind:filters.alternate==="no"?!!kind:kind!==filters.alternate)continue;
    }
    if(filters.finish && finishes[l.finish]!==filters.finish)continue;
    if(codes?.length&&!codes.includes(p.code.toUpperCase()))continue;
    if(filters.rarity?.length&&!filters.rarity.includes(p.rarity))continue;
    if(filters.type && !p.type_line.split(' — ')[0].includes(filters.type))continue;
    if(filters.color?.length&&!matchesColors(p,filters.color))continue;
    if(terms.length && !terms.every(t=>p.text.includes(t) || fold(l.tags.join(" ")).includes(t)))continue;
    out.push(l);
  }
  const compare=(mode,a,b)=>{
    if(mode==="name"||mode==="name-desc")return alphabetical.compare(a.card_name,b.card_name)*(mode==="name"?1:-1);
    if(mode==="type")return alphabetical.compare(a.type_line,b.type_line);
    return window.DeckadenceCardSorting.compare(mode,a,b);
  };
  const count=l=>scope==="upgrades"?available(l):scope==="decks"?used(l):scope==="deck"?l.assign[id]:l.qty;
  return out.sort((a,b)=>(sort==="qty"?count(b)-count(a):sort==="recent"?0:
    compare(sort,byID.get(a.uid),byID.get(b.uid))) || b.order-a.order);
}
window.CatalogueInventory={lots,byID,sets,rules,palette,decks,finishes,statuses,used,includesUpgrades,available,free,
  fold,words,slug,summary,results,commit,revert,load,loadArtwork,newId,switched,
  get revision(){return revision;},get binders(){return binders;},
  get undo(){return undo;},get busy(){return busy;}};
})();
