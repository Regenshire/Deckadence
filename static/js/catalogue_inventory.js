// Entries are keyed independently of the printing so the same card can have multiple artworks.
(() => {
"use strict";
const base=document.getElementById("catalogue").dataset.url;
const statuses=["Owned","Proxy","Wish list"];
const finishes=["Regular","Foil","Etched"];
const treatmentOptions=Object.fromEntries(JSON.parse(document.getElementById("catalogue").dataset.treatments||"[]"));
// Styles describe every copy of a printing. Foil tags only describe its foil slot.
function matchesTreatment(card,finish,selected){
  if(!selected?.length)return true;
  const {styles=[],treatments=[]}=card;
  if(styles.some(key=>selected.includes(key)))return true;
  if(finish===2)return selected.includes("etched");
  if(finish===1)return treatments.length
    ?treatments.some(key=>selected.includes(key))
    :selected.includes("traditionalfoil");
  return !styles.length&&selected.includes("default");
}
const decks=Object.create(null), sets=Object.create(null), rules=Object.create(null);
const byID=new Map(),lots=new Map(),destinations=Object.create(null);
let binders=[],revision=0,undo=null,busy=false,artwork={};
async function loadArtwork(){
  artwork=(await api(base+"/artwork")).artwork;
}
const palette=["#69a2ff","#c199fd","#60cfa9","#ffaf67","#899bb5","#ed84ab"];
const fold=x=>String(x).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[’']/g,"").trim();
const words=q=>fold(q).split(/\s+/).filter(Boolean);
const total=byDestination=>Object.values(byDestination||{}).reduce((a,b)=>a+b,0);
const inDecks=l=>total(l.assign),inSets=l=>total(l.setAssign);
const used=l=>inDecks(l)+inSets(l)+(l.unavailable||0);
function amount(l,scope,id){
  switch(scope){
    case "upgrades":return available(l);
    case "decks":return inDecks(l);
    case "deck":return l.assign[id]||0;
    case "sets":return inSets(l);
    case "set":return l.setAssign?.[id]||0;
    case "unavailable":return l.unavailable||0;
    default:return l.qty;
  }
}
const free=l=>l.status===2?0:l.qty-used(l);
// Binder IDs are stable array positions. Presentation order follows the tree,
// so moving a folder never renumbers the cards or other pending scans.
let treeSource,tree;
function binderTree(){
  if(treeSource===binders)return tree;
  const nodes=binders.map((b,id)=>({id,parent:b.parent??-1,children:[]}));
  const roots=[],ordered=[];
  for(const node of nodes)(nodes[node.parent]?.children||roots).push(node);
  // Array indices are permanent binder IDs. Sort only the sibling lists.
  const byOrder=(a,b)=>(binders[a.id].order??a.id)-(binders[b.id].order??b.id);
  roots.sort(byOrder);
  for(const node of nodes)node.children.sort(byOrder);
  const pending=roots.slice().reverse();
  while(pending.length){
    const node=pending.pop(),parent=nodes[node.parent],b=binders[node.id];
    node.path=parent?parent.path+" / "+b.name:b.name;
    node.ancestors=parent?[...parent.ancestors,parent.id]:[];
    node.included=b.includeInUpgrades!==false&&parent?.included!==false;
    ordered.push(node);
    for(let i=node.children.length-1;i>=0;i--)pending.push(node.children[i]);
  }
  treeSource=binders;
  return tree={nodes,ordered,roots};
}
const binderPath=id=>binderTree().nodes[id]?.path||"Unsorted";
const includesUpgrades=binder=>binderTree().nodes[binder]?.included!==false;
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
  for(const [uid,oracle,name,code,no,rarity,type,cost,mana_value,identity,setName,icon,description,digital,dual,surge,implicitFinish=0,scryfallId="",styles=[],treatments=[]] of cards){
    let colors="";
    try{colors=JSON.parse(identity||"[]").join("");}catch{}
    const set=setName||code||"Unknown set",card_name=name||"Printing unavailable",type_line=type||"";
    const text=fold([card_name,code,'#'+no,code+no,set,type_line].join(' '));
    byID.set(uid,{uid,oracle:oracle||uid,card_name,code:code||"",no:no||"",rarity:rarity||"",type_line,
      cost:cost||"",mana_value,digital:!!digital,dual:!!dual,surge:!!surge,implicitFinish,scryfallId:scryfallId||"",styles,treatments,colors,color_identity_json:[...colors],set,icon,text});
    if(code)sets[code]=[set,icon];
    rules[oracle||uid]=description;
  }
}
async function load(){
  const data=await api(base+"/state");
  Object.assign(decks,data.decks);
  Object.assign(destinations,data.destinations);
  binders=data.binders;revision=data.revision;
  register(data.cards);
  for(const [id,uid,qty,status,finish,binder,tags,order,assign] of data.rows)
    lots.set(id,{id,uid,qty,status,quality:data.qualities?.[id]||"NM",finish:finish||byID.get(uid)?.implicitFinish||0,binder,tags,order,assign,unavailable:0,setAssign:{},...data.reservations?.[id]});
}
async function commit(changes,label,nextBinders=binders,add=false){
  if(busy)throw Error("Wait for the current edit to finish.");
  busy=true;
  try{
    const input=Object.fromEntries(changes);
    const data=await api(base+"/change",{revision,binders:nextBinders,changes:input,add});
    // Undo captures one previous row per actual destination, including a
    // batch with several scans of the same printing.
    if(data.quantities)changes=Object.entries(data.quantities).map(([id,qty])=>
      [id,{...(lots.get(id)||input[id]),qty}]);
    const before={label,binders,rows:changes.map(([id])=>[id,lots.get(id)||null])};
    register(data.cards);
    for(const [id,entry] of changes){
      if(!entry){lots.delete(id);continue;}
      const {splitFrom,...next}=entry;
      next.finish=next.finish||byID.get(next.uid)?.implicitFinish||0;
      next.order=data.positions[id]??entry.order;
      // Undo must send explicit zero reservations even for a newly scanned entry.
      lots.set(id,{unavailable:0,setAssign:{},quality:"NM",...next});
    }
    revision=data.revision;binders=nextBinders;undo=before;
    return data.targets;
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
  lots.set(data.entry,{...entry,uid:data.uid,finish:entry.finish||byID.get(data.uid)?.implicitFinish||0});
  revision=data.revision;undo=null;
}
function summary(){
  const counts={all:0,owned:0,proxy:0,wish:0,upgrades:0,decks:0,sets:0,unavailable:0};
  const locations=new Map(),tags=new Map();
  for(const l of lots.values()){
    counts.all+=l.qty;
    counts[["owned","proxy","wish"][l.status]]+=l.qty;
    counts.upgrades+=available(l);
    counts.decks+=inDecks(l);
    counts.sets+=inSets(l);
    counts.unavailable+=l.unavailable||0;
    locations.set(l.binder,(locations.get(l.binder)||0)+l.qty);
    for(const tag of l.tags)tags.set(tag,(tags.get(tag)||0)+l.qty);
  }
  const directLocations=new Map(locations);
  const {ordered}=binderTree();
  for(let i=ordered.length-1;i>=0;i--){
    const {id,parent}=ordered[i];
    if(parent!==-1)locations.set(parent,(locations.get(parent)||0)+(locations.get(id)||0));
  }
  return {counts,locations,directLocations,tags};
}
function match(l,scope,id,includeSubfolders) {
  switch(scope){
    case "owned":return l.status===0;
    case "proxy":return l.status===1;
    case "wish":return l.status===2;
    case "upgrades":case "decks":case "deck":case "sets":case "set":case "unavailable":
      return amount(l,scope,id)>0;
    case "binder":return l.binder===+id || (includeSubfolders && binderTree().nodes[l.binder]?.ancestors.includes(+id));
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
    if(!match(l,scope,id,filters.subfolders))continue;
    const p=byID.get(l.uid);
    if(filters.tags.length&&!filters.tags.some(t=>l.tags.includes(t)))continue;
    if(filters.excluded?.some(t=>l.tags.includes(t)))continue;
    if(filters.status && statuses[l.status]!==filters.status)continue;
    if(filters.digital && p.digital!==(filters.digital==="only"))continue;
    if(filters.duplicates&&(l.status===2||!(quantities.get(p.oracle)>1)))continue;
    if(manaTest&&(p.mana_value==null||!manaTest(+p.mana_value,+filters.mana)))continue;
    if(filters.alternate){
      const kind=l.status===1?artwork[l.id]:undefined;
      if(filters.alternate==="yes"?!kind:filters.alternate==="no"?!!kind:kind!==filters.alternate)continue;
    }
    if(filters.finish && finishes[l.finish]!==filters.finish)continue;
    if(!matchesTreatment(p,l.finish,filters.treatment))continue;
    if(codes?.length&&!codes.includes(p.code.toUpperCase()))continue;
    if(filters.rarity?.length&&!filters.rarity.includes(p.rarity))continue;
    if(filters.type && !p.type_line.split(' — ')[0].includes(filters.type))continue;
    if(filters.color?.length&&!matchesColors(p,filters.color))continue;
    if(terms.length && !terms.every(t=>p.text.includes(t) || fold(l.tags.join(" ")).includes(t)))continue;
    out.push(l);
  }
  const compare=(mode,a,b)=>{
    if(mode==="name"||mode==="name-desc")return alphabetical.compare(a.card_name,b.card_name)*(mode==="name"?1:-1);
    if(mode==="setNumber")return alphabetical.compare(a.code,b.code)||alphabetical.compare(a.no,b.no);
    if(mode==="type")return alphabetical.compare(a.type_line,b.type_line);
    return window.DeckadenceCardSorting.compare(mode,a,b);
  };
  const count=l=>amount(l,scope,id);
  return out.sort((a,b)=>(sort==="qty"?count(b)-count(a):sort==="recent"?0:
    compare(sort,byID.get(a.uid),byID.get(b.uid))) || b.order-a.order);
}
// Binder preferences seed new entries only. Moving or editing a lot preserves its values.
function defaultsFor(binder,tags=[],status=0){
  const b=binders[binder];
  return {binder,status:b?.defaultStatus??status,finish:b?.defaultFinish??0,
    tags:slug([...(b?.defaultTags||[]),...tags])};
}
function switchDefaults(previous,binder,current,filters=[],status=0){
  const inherited=new Set((binders[previous]?.defaultTags||[]).map(fold));
  return defaultsFor(binder,[...filters,...current.filter(t=>!inherited.has(fold(t)))],status);
}
window.CatalogueInventory={binderTree,binderPath,defaultsFor,switchDefaults,lots,byID,sets,rules,palette,decks,destinations,finishes,statuses,inDecks,inSets,amount,used,includesUpgrades,available,free,
  treatmentOptions,matchesTreatment,fold,words,slug,summary,results,commit,revert,load,loadArtwork,newId,switched,
  get revision(){return revision;},get binders(){return binders;},
  get undo(){return undo;},get busy(){return busy;}};
})();
