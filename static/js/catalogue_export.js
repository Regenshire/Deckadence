// Catalogue exports stay in the browser. Never use printing UUIDs as Scryfall IDs.
const moxGrades = {NM:"Near Mint", LP:"Good (Lightly Played)", MP:"Played", HP:"Heavily Played", DMG:"Damaged"};
const finishes = ["", "foil", "etched"];
const moxHeader = ["Count","Tradelist Count","Name","Edition","Condition","Language","Foil","Tags",
  "Last Modified","Collector Number","Alter","Proxy","Purchase Price"];
const archHeader = ["Quantity","Name","Finish","Condition","Date Added","Language","Purchase Price",
  "Tags","Edition Name","Edition Code","Multiverse Id","Scryfall ID","MTGO ID","Collector Number"];
const customFields = {
  quantity:"Quantity", name:"Card", code:"Set code", number:"Collector number", set:"Set name",
  finish:"Finish", quality:"Card quality", status:"Status", binder:"Binder", tags:"Tags",
  rarity:"Rarity", type:"Type", mana:"Mana cost", available:"Available for upgrades",
  decks:"In decks", deckNames:"Deck assignments", sets:"In sets", setNames:"Set assignments",
  held:"Not available", copies:"Total copies", uid:"Printing UUID", scryfall:"Scryfall ID", entry:"Entry ID"
};
const sum = rows => rows.reduce((n,r)=>n+r.quantity,0);
const tags = (r,arch) => [...new Set([...r.tags, ...(r.status==="Wish list"||arch&&r.status==="Proxy"?[r.status]:[])])].join(", ");
// Both names are significant on a single face (split and Adventure cards).
const platformName = r => r.frontOnly ? r.name.split(/\s*\/\/\s*/,1)[0] : r.name;
const moxRow = r => [r.quantity,0,platformName(r),r.code.toLowerCase(),moxGrades[r.quality],"English",finishes[r.finish],
  tags(r,false),"",r.number,"False",r.status==="Proxy"?"True":"False",""];
const archRow = r => [r.quantity,platformName(r),["Normal","Foil","Etched"][r.finish],r.quality==="DMG"?"D":r.quality,
  "","EN","",tags(r,true),r.set,r.code.toLowerCase(),"",r.scryfall||"","",r.number];

function cell(value) {
  let s=String(value??"");
  if(/^[\s]*[=+@-]/.test(s))s="'"+s;
  return '"'+s.replaceAll('"','""')+'"';
}
function delimited(header,rows,delimiter=",") {
  const data=header?[header,...rows]:rows;
  return data.map(row=>row.map(cell).join(delimiter)).join("\r\n")+"\r\n";
}
function table(header,rows,delimiter=",",showHeader=true) {
  return {header,rows,ext:delimiter==="\t"?"tsv":"csv",
    text:()=>delimited(showHeader?header:null,rows,delimiter)};
}
// Deck import is one card per line. Keep the full collector number and finish.
// Moxfield uses the same full printing order as Chaos Draft, plus finish markers.
const deckFormats = {
  moxfield: {quantity:String, set:code=>"("+code.toUpperCase()+")"},
  archidekt: {quantity:n=>n+"x", set:code=>"("+code.toLowerCase()+")"},
  manapool: {quantity:String, set:code=>"["+code.toUpperCase()+"]"},
  // Deck Builder combines card names. Editions and finishes are chosen there.
  cardkingdom: {quantity:String, nameOnly:true}
};
const singleLine = value => String(value??"").replace(/[\r\n]+/g," ").trim();
export function deckLines(entries,target="moxfield") {
  const format=deckFormats[target],lines=new Map();
  for(const row of entries){
    const name=singleLine(platformName(row)),code=singleLine(row.code),number=singleLine(row.number);
    const printing=code&&!format.nameOnly?" "+format.set(code)+(number?" "+number:""):"";
    const finish=row.finish===1?" *F*":row.finish===2?" *E*":"";
    const key=format.nameOnly?name:name+printing+finish;
    lines.set(key,(lines.get(key)||0)+row.quantity);
  }
  return [...lines].map(([identity,n])=>format.quantity(n)+" "+identity);
}

// Accept quoted fields, embedded line breaks, doubled quotes and a UTF-8 BOM.
function readCSV(text) {
  text=text.replace(/^\uFEFF/,"");
  const records=[];
  let row=[],value="",quoted=false;
  for(let n=0;n<text.length;n++){
    const ch=text[n];
    if(ch==='"'){
      if(quoted&&text[n+1]==='"'){value+='"';n++;}
      else if(quoted||!value)quoted=!quoted;
      else value+=ch;
    }else if(!quoted&&ch===","){row.push(value);value="";}
    else if(!quoted&&(ch==="\n"||ch==="\r")){
      row.push(value);
      if(row.some(s=>s.trim()))records.push(row);
      row=[];value="";
      if(ch==="\r"&&text[n+1]==="\n")n++;
    }else value+=ch;
  }
  if(quoted)throw Error("The CSV ends inside a quoted field. Export a fresh file from Moxfield.");
  if(value||row.length)records.push([...row,value]);
  return records;
}
const importedGrades=new Map(Object.entries({
  "near mint":"NM",nm:"NM","good (lightly played)":"LP","lightly played":"LP","light play":"LP",lp:"LP",
  played:"MP","moderately played":"MP","medium play":"MP",mp:"MP","heavily played":"HP","heavy play":"HP",
  hp:"HP",damaged:"DMG",dm:"DMG",d:"DMG",dmg:"DMG"
}));
export function parseMoxfield(text) {
  const [first,...records]=readCSV(text);
  const columns=(first||[]).map(s=>s.toLowerCase().trim());
  if(!["count","name","edition","collector number","condition","foil","language"].every(h=>columns.includes(h)))
    throw Error("Choose a Moxfield collection or binder CSV with set, collector number, condition and foil columns.");
  return records.map((cells,index)=>{
    const get=h=>(cells[columns.indexOf(h)]||"").trim();
    const grade=get("condition").toLowerCase()||"nm", language=get("language").toLowerCase();
    const item={name:get("name"),code:get("edition"),number:get("collector number"),quantity:Number(get("count")),
      quality:importedGrades.get(grade)||grade.toUpperCase(),finish:finishes.indexOf(get("foil").toLowerCase()),
      language:["en","english"].includes(language)?"en":language,
      status:/^(true|yes|1)$/i.test(get("proxy"))?"Proxy":"Owned"};
    if(cells.length!==columns.length||!get("count")||!item.code||!item.number||!item.name||!item.quality||item.finish<0||
      !Number.isSafeInteger(item.quantity)||item.quantity<0)
      throw Error("Check row "+(index+2)+" in the Moxfield CSV. No changes were made.");
    return item;
  });
}
function printingKey(r) {
  return JSON.stringify([r.code.toLowerCase(),String(r.number).trim().toLowerCase().replace(/^0+(?=\d)/,""),
    r.finish,r.quality,r.status==="Proxy",r.language||"en"]);
}
export function compareMoxfield(entries,remote) {
  const left=new Map(),additions=[];
  for(const item of remote){
    const key=printingKey(item),existing=left.get(key);
    if(existing)existing.quantity+=item.quantity;
    else left.set(key,{...item});
  }
  for(const row of entries){
    if(!singleLine(row.code)||!singleLine(row.number))throw Error("Every card needs a set code and collector number for comparison.");
    const found=left.get(printingKey(row)),matched=Math.min(found?.quantity||0,row.quantity);
    if(found)found.quantity-=matched;
    if(matched<row.quantity)additions.push({...row,quantity:row.quantity-matched});
  }
  return {additions,extras:[...left.values()].filter(r=>r.quantity)};
}
const extrasReport = rows => table(["Extra copies","Card","Set","Collector number","Finish","Quality","Language","Status"],
  rows.map(r=>[r.quantity,r.name,r.code,r.number,finishes[r.finish]||"normal",r.quality,r.language,r.status]));

export function formatList(rows,target,options={}) {
  if(Object.hasOwn(deckFormats,target)){
    // Collection import is a separate destination. A missing mode must always
    // produce the same deck text as the default preview, clipboard and TXT.
    if((target==="moxfield"||target==="archidekt")&&(options.mode==="collection"||options.mode==="compare")){
      return target==="moxfield"?table(moxHeader,rows.map(moxRow)):table(archHeader,rows.map(archRow));
    }
    const lines=deckLines(rows,target);
    return {ext:"txt",lines,text:()=>lines.join("\n")};
  }
  const fields=options.fields||Object.keys(customFields);
  return table(fields.map(k=>customFields[k]),rows.map(r=>fields.map(k=>k==="finish"?r.finishName:
    k==="tags"?r.tags.join(", "):r[k])),options.delimiter,options.header);
}

// A JSON snapshot keeps full entries and reservations even when a view shows only reserved quantities.
function backup(inv,entries,whole) {
  const folders=new Set(),deckIds=new Set(),codes=new Set(),tree=inv.binderTree();
  const cards=entries.map(r=>{
    const lot=inv.lots.get(r.entry);
    if(lot.binder>=0){
      folders.add(lot.binder);
      for(const id of tree.nodes[lot.binder].ancestors)folders.add(id);
    }
    Object.keys(lot.assign).forEach(id=>deckIds.add(id));
    Object.keys(lot.setAssign||{}).forEach(code=>codes.add(code));
    return {...lot,name:r.name,setCode:r.code,collectorNumber:r.number,scryfallId:r.scryfall||"",setName:r.set,finishName:r.finishName,
      binderPath:r.binder,statusName:r.status};
  });
  return JSON.stringify({format:"deckadence-catalogue",version:1,createdAt:new Date().toISOString(),
    revision:inv.revision,binders:inv.binders.map((b,id)=>({...b,id})).filter(b=>whole||folders.has(b.id)),
    decks:Object.fromEntries([...deckIds].map(id=>[id,inv.decks[id]])),
    sets:Object.fromEntries([...codes].map(c=>[c,inv.destinations[c]?.[0]||c])),cards},null,2);
}
function download(file,name) {
  const mime={csv:"text/csv",tsv:"text/tab-separated-values",txt:"text/plain",json:"application/json"};
  const url=URL.createObjectURL(new Blob([file.text()],{type:mime[file.ext]+";charset=utf-8"}));
  const a=document.createElement("a");
  a.href=url;
  a.download=name+"."+file.ext;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
const targets=[["moxfield","Moxfield","layer-group"],["archidekt","Archidekt","cubes"],
  ["custom","Custom","sliders"],["backup","Backup","box-archive"]];
const copyText=async text=>{
  if(navigator.clipboard?.writeText){
    try{await navigator.clipboard.writeText(text);return;}catch{}
  }
  // The LAN HTTP interface may not have access to the Clipboard API.
  const area=document.createElement("textarea");
  area.style.cssText="position:fixed;left:0;top:0;opacity:0";
  area.value=text;
  document.querySelector("#catalogue").shadowRoot.querySelector("#popup").append(area);
  try{area.select();if(!document.execCommand("copy"))throw Error("Clipboard unavailable. Download the file instead.");}
  finally{area.remove();}
};

export function openExport({dialog,modal,inv,rows,selected,viewName,amount,finishName}) {
  const {icon:I,escapeText:E}=window.CommanderCards;
  const tree=inv.binderTree(),checked=rows.filter(l=>selected.has(l.id));
  // Keep matches in catalogue order and include checked entries hidden by filters.
  if(checked.length<selected.size){
    const matched=new Set(checked.map(l=>l.id));
    for(const id of selected.keys())if(!matched.has(id))checked.push(inv.lots.get(id));
  }
  const count=n=>n.toLocaleString("en-US");
  const option=(key,name)=>'<option value="'+key+'">'+E(name)+'</option>';
  dialog("export","Export cards",`
    <div class="export-tabs" role="group" aria-label="Export format">
      ${targets.map(([key,label,icon])=>`<button type="button" data-format="${key}" aria-pressed="${key==="moxfield"}">${I(icon)} ${label}</button>`).join("")}
    </div>
    <div class="export-choices">
      <label class="field">Cards<select id="exportScope">
        ${checked.length?option("selected","Selected cards ("+count(checked.length)+")"):""}
        ${option("view","Current view · "+viewName)}${option("all","Entire catalogue")}
        <optgroup label="Binders and folders">${tree.ordered.map(node=>option(node.id,node.path)).join("")}
          ${option(-1,"Unsorted")}</optgroup>
      </select></label>
      <label class="field" id="exportModeField">Format<select id="exportMode"></select></label>
    </div>
    <div class="export-status" role="group" aria-label="Include statuses">
      ${inv.statuses.map((status,i)=>`<label class="tick"><input type="checkbox" data-export-status="${i}" checked>${E(status)} <small></small></label>`).join("")}
    </div>
    <div id="exportCustom" hidden>
      <details><summary>Choose columns <span></span></summary>
        <div class="export-columns">
          ${Object.entries(customFields).map(([key,label])=>`<label class="tick"><input type="checkbox" value="${key}" checked>${E(label)}</label>`).join("")}
        </div>
      </details>
      <label class="tick"><input type="checkbox" id="exportHeader" checked>Include headers</label>
    </div>
    <div id="exportCompare" hidden>
      <label class="field">Moxfield collection or binder CSV<input type="file" id="moxFile" accept=".csv,text/csv"></label>
      <div id="compareResult" aria-live="polite"></div>
    </div>
    <p id="exportHelp"></p>
    <div class="export-head"><b>Preview</b><span id="exportCount"></span></div>
    <div id="exportPreview" tabindex="0" aria-label="File preview"></div>`);
  const form=modal.querySelector("#form"),$=s=>form.querySelector(s);
  form.insertAdjacentHTML("beforeend",`<div class="modalfoot">
    <button type="button" id="extraCopies" hidden>Extra copies CSV</button>
    <button type="button" id="copyExport">${I("copy")} Copy</button>
    <button type="submit" class="primary" id="saveExport"></button></div>`);
  const scope=$("#exportScope"),mode=$("#exportMode"),preview=$("#exportPreview"),error=$("#error");
  const statuses=[...form.querySelectorAll("[data-export-status]")];
  const copy=$("#copyExport"),save=$("#saveExport"),extras=$("#extraCopies");
  const now=new Date(),today=new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,10);
  let target="moxfield",remote,file,report,reading=false,fileError="",copyTimer;
  function configure(next){
    target=next;
    for(const button of form.querySelectorAll("[data-format]"))button.setAttribute("aria-pressed",String(button.dataset.format===target));
    mode.innerHTML=target==="backup"?option("backup","Catalogue JSON"):
      target==="custom"?option("csv","CSV · Commas")+option("tsv","TSV · Tabs")+option("semi","CSV · Semicolons"):
      option("list","Deck list · TXT")+
      '<optgroup label="Collection only">'+option("collection","Collection import · CSV")+
      (target==="moxfield"?option("compare","Compare with Moxfield CSV"):"")+"</optgroup>";
    mode.disabled=target==="backup";
    $("#exportCustom").hidden=target!=="custom";
    render();
  }
  function makeRows(){
    let source=rows;
    if(scope.value==="selected")source=checked;
    else if(scope.value==="all")source=[...inv.lots.values()];
    else if(scope.value!=="view"){
      const id=Number(scope.value);
      source=[...inv.lots.values()].filter(l=>l.binder===id||tree.nodes[l.binder]?.ancestors.includes(id));
    }
    const partial=target!=="backup"&&["view","selected"].includes(scope.value);
    const counts=[0,0,0],result=[];
    const assignments=(obj,name)=>Object.entries(obj||{}).map(([key,n])=>name(key)+" ×"+n).join(", ");
    for(const l of source){
      const origin=partial&&scope.value==="selected"&&selected.get(l.id);
      const quantity=origin?inv.amount(l,origin.scope,origin.id):partial?amount(l):l.qty;
      counts[l.status]+=quantity;
      if(!statuses[l.status].checked)continue;
      const p=inv.byID.get(l.uid);
      // An already-running server can still send the older inventory without the layout flag.
      const frontOnly=p.frontOnly??(p.dual||p.card_name.includes("//")&&/\bmelds?\b/i.test(inv.rules?.[p.oracle]||""));
      result.push({entry:l.id,uid:l.uid,quantity,copies:l.qty,name:p.card_name,frontOnly,code:p.code,number:String(p.no??""),
        set:p.set,quality:l.quality||"NM",finish:l.finish,finishName:finishName(l),status:inv.statuses[l.status],
        binder:inv.binderPath(l.binder),tags:l.tags,rarity:p.rarity,type:p.type_line,mana:p.cost,
        available:inv.available(l),decks:inv.inDecks(l),deckNames:assignments(l.assign,k=>inv.decks[k]),
        sets:inv.inSets(l),setNames:assignments(l.setAssign,k=>k),held:l.unavailable||0,scryfall:p.scryfallId});
    }
    statuses.forEach((box,i)=>{
      box.parentElement.querySelector("small").textContent=count(counts[i]);
      box.disabled=!counts[i];
    });
    return result;
  }
  function showPreview(out){
    const n=5;
    if(out.lines){
      preview.innerHTML="<pre>"+E(out.lines.slice(0,n).join("\n"))+"</pre>";
      return;
    }
    const cells=(values,tag)=>values.map(v=>"<"+tag+">"+E(String(v??""))+"</"+tag+">").join("");
    preview.innerHTML="<table>"+(out.header?"<thead><tr>"+cells(out.header,"th")+"</tr></thead>":"")+
      "<tbody>"+out.rows.slice(0,n).map(r=>"<tr>"+cells(r,"td")+"</tr>").join("")+"</tbody></table>";
  }
  function render(){
    error.textContent="";
    clearTimeout(copyTimer);
    copy.innerHTML=I("copy")+" Copy";
    report=null;file=null;
    extras.hidden=true;
    let data=makeRows(),help="",empty="No cards match this selection.";
    const compare=mode.value==="compare";
    $("#exportCompare").hidden=!compare;
    $("#compareResult").textContent="";
    const fields=[...form.querySelectorAll(".export-columns input:checked")].map(el=>el.value);
    $("#exportCustom summary span").textContent="("+fields.length+")";
    if(target==="backup"){
      help="Saves the selected entries with their full quantities, tags, binder settings and reservations. Artwork files and deck contents are separate.";
      const whole=(scope.value==="all"||scope.value==="view")&&data.length===inv.lots.size;
      const entries=data;
      file={ext:"json",text:()=>backup(inv,entries,whole),
        header:["Card","Set","Number","Quantity","Status","Quality","Binder"],
        rows:data.map(r=>[r.name,r.code,r.number,r.quantity,r.status,r.quality,r.binder])};
    }else if(target==="custom"){
      if(!fields.length){empty="Choose at least one column.";data=[];}
      file=formatList(data,target,{fields,delimiter:mode.value==="tsv"?"\t":mode.value==="semi"?";":",",header:$("#exportHeader").checked});
      if(!$("#exportHeader").checked)file.header=null;
    }else if(mode.value==="list"){
      help=target==="moxfield"?
        "Paste into Moxfield’s Main Deck editor or choose Import from File and select the TXT.":
        "Open Import in the Archidekt deck editor and paste this list.";
      help+=" The list includes quantities, printings and finishes.";
      if(data.some(r=>r.status!=="Owned"))help+=" Proxies and wish list cards count as deck copies.";
      if(data.some(r=>r.uid.startsWith("custom-")))help+=" Custom printings may be unavailable on this site.";
      file=formatList(data,target);
    }else{
      if(compare){
        help="Compare a Moxfield collection or binder export. Download additions for the collection importer. Extra copies are listed separately.";
        if(!remote){
          data=[];
          empty=reading?"Reading CSV…":fileError||"Choose a CSV to see missing cards.";
        }else{
          try{
            const diff=compareMoxfield(data,remote);
            data=diff.additions;
            const extra=sum(diff.extras);
            $("#compareResult").textContent=count(sum(data))+" to add · "+count(extra)+" extra in the file";
            if(extra){report=extrasReport(diff.extras);extras.hidden=false;}
            empty="No copies to add.";
          }catch(err){data=[];empty=err.message;}
        }
      }else{
        help=target==="moxfield"?"Use this CSV in Moxfield’s collection or binder importer.":"Use this CSV in Archidekt’s collection importer.";
        help+=" For a deck, select Deck list · TXT.";
      }
      if(data.some(r=>r.status==="Wish list"))help+=" Wish list entries import as cards tagged “Wish list”.";
      if(target==="archidekt"&&data.some(r=>r.status==="Proxy"))help+=" Proxies are tagged “Proxy”.";
      if(data.some(r=>r.uid.startsWith("custom-")))help+=" Custom printings may be unavailable on this site.";
      file=formatList(data,target,{mode:mode.value});
    }
    $("#exportHelp").textContent=help;
    $("#exportHelp").hidden=!help;
    const length=file.lines?.length??file.rows.length,qty=sum(data);
    $("#exportCount").textContent=count(qty)+(qty===1?" card":" cards")+" · "+count(length)+(length===1?" row":" rows")+
      (length>5?" · first 5 shown":"");
    if(length)showPreview(file);
    else preview.textContent=target==="backup"&&!inv.lots.size?"This backup includes your binder settings.":empty;
    copy.disabled=save.disabled=!length&&(target!=="backup"||inv.lots.size>0);
    copy.hidden=target==="backup"||mode.value==="collection"||compare;
    save.innerHTML=I("download")+" "+(compare?"Download additions CSV":target==="backup"?"Download backup":"Download "+file.ext.toUpperCase());
  }
  function filename(suffix){
    const folder=scope.value==="view"?viewName:scope.value==="selected"?"selected":scope.value==="all"?"catalogue":inv.binderPath(+scope.value);
    const label=folder.replace(/[^\p{L}\p{N}]+/gu,"-").slice(0,65).replace(/^-+|-+$/g,"").toLowerCase();
    return ["deckadence",label,target,suffix===target?"":suffix,today].filter(Boolean).join("-");
  }
  form.querySelector(".export-tabs").addEventListener("click",event=>{
    const button=event.target.closest("[data-format]");
    if(button&&button.dataset.format!==target)configure(button.dataset.format);
  });
  form.addEventListener("change",async event=>{
    if(event.target.id==="moxFile"){
      const input=event.target,chosen=input.files[0];
      remote=null;fileError="";reading=!!chosen;render();
      if(!chosen)return;
      try{
        const text=await chosen.text();
        if(input.files[0]!==chosen)return;
        remote=parseMoxfield(text);
      }catch(err){fileError=err.message;}
      if(input.files[0]!==chosen)return;
      reading=false;
    }
    render();
  });
  form.addEventListener("submit",event=>{
    event.preventDefault();event.stopPropagation();
    if(file&&!save.disabled)download(file,filename(mode.value==="compare"?"additions":mode.value));
  });
  extras.onclick=()=>{if(report)download(report,filename("extra-copies"));};
  copy.onclick=async()=>{
    if(copy.disabled||copy.hidden)return;
    const current=file;
    try{
      await copyText(current.text());
      if(file!==current)return;
      copy.textContent="Copied";
      clearTimeout(copyTimer);
      copyTimer=setTimeout(()=>{copy.innerHTML=I("copy")+" Copy";},1500);
    }catch(err){error.textContent=err.message;}
  };
  modal.addEventListener("close",()=>{clearTimeout(copyTimer);form.remove();},{once:true});
  configure(target);
}
