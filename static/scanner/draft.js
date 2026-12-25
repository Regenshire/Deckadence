"use strict";
// One pending batch per browser origin. Persist catalogue metadata only.
// Never serialize a live scan object: it can contain a photo or camera features.
window.createScanDraft=function({inv,base,toast}) {
  const key="deckadence.scanner.batch.v1";
  const clientKey="deckadence.scanner.client";
  let last,attempts=[],failed=false;
  const pick=(object,fields)=>Object.fromEntries(fields.filter(k=>object[k]!=null).map(k=>[k,object[k]]));
  const destination=["binder","status","qty","finish","tags"];
  const details=[...destination,"id","evidence","reason","finishWarning","edited","manualFinish",
    "slot","includeUid","initialFinish","autoFinish","detectedFinish","overlapId"];
  const printing=["uid","printingId","name","set","code","no","icon","rarity","implicitFinish","foilLabel","surge"];
  function warn(message) {
    if(!failed) toast(message);
    failed=true;
  }
  function save(rows,defaults,options) {
    try {
      if(localStorage.getItem(key)!==last) {
        warn("This batch changed in another tab. Changes here are not backed up.");
        return;
      }
      if(!rows.length) {
        if(last!==null) localStorage.removeItem(key);
        last=null;attempts=[];failed=false;
        return;
      }
      const cards=new Map(),folders={};
      function uid(card) {
        if(!card) return null;
        if(!cards.has(card.uid)) cards.set(card.uid,pick(card,printing));
        return card.uid;
      }
      function rememberFolder({binder}) {
        if(binder>=0 && inv.binders[binder]) folders[binder]=inv.binderPath(binder);
      }
      rememberFolder(defaults);
      const saved=rows.map(row=>{
        rememberFolder(row);
        return {...pick(row,details),page:row.page?.number,card:uid(row.card),
          candidates:row.candidates.map(uid),empty:row.state==="empty",review:row.state==="review"};
      });
      const raw=JSON.stringify({attempts,defaults:pick(defaults,destination),folders,...options,
        rows:saved,cards:[...cards.values()]});
      if(last!==raw) localStorage.setItem(key,raw);
      last=raw;failed=false;
    } catch {
      warn("Couldn’t save this batch in the browser. Keep the tab open.");
    }
  }
  function load() {
    try {
      const raw=localStorage.getItem(key);
      if(raw===last) return;
      last=raw;
      if(!raw) {attempts=[];return {rows:[]};}
      const data=JSON.parse(raw);
      // Only drop the exact rows covered by a confirmed transaction.
      // More cards may have arrived after the network lost its reply.
      const saved=new Set((data.attempts||[]).filter(a=>inv.scanReceipts.has(a.token)).flatMap(a=>a.ids));
      const pages=new Map();
      const cards=new Map(data.cards.map(item=>{
        const card=pick(item,printing);
        card.preview=base+"/thumbnail/"+encodeURIComponent(card.uid);
        return [card.uid,card];
      }));
      const folderIds=new Map([[-1,-1]]);
      for(const [id,path] of Object.entries(data.folders)) {
        const match=inv.binderTree().ordered.find(node=>node.path===path);
        if(match) folderIds.set(+id,match.id);
      }
      const rows=data.rows.filter(row=>!saved.has(row.id)).map(item=>{
        if(!Number.isSafeInteger(item.id) || !Number.isSafeInteger(item.qty) ||
           !inv.statuses.includes(item.status) || !Array.isArray(item.tags)) throw Error();
        const card=cards.get(item.card)||null;
        const row={...pick(item,details),card,crop:"",candidates:item.candidates.map(id=>cards.get(id)).filter(Boolean),
          state:item.empty?"empty":card&&!item.review?"ready":"review"};
        if(Number.isSafeInteger(item.page) && Number.isSafeInteger(item.slot)) {
          if(!pages.has(item.page)) pages.set(item.page,{number:item.page});
          row.page=pages.get(item.page);
        }
        if(!card) row.reason="No scan photo saved. Choose the card or remove this scan and rescan.";
        if(!folderIds.has(row.binder)) {
          row.binder=-1;row.state="review";
          row.reason="The destination binder changed. Choose where to put this card.";
        } else row.binder=folderIds.get(row.binder);
        return row;
      });
      const defaults=pick(data.defaults,destination);
      defaults.binder=folderIds.get(defaults.binder)??-1;
      attempts=[];
      return {...data,rows,defaults};
    } catch {
      warn("Couldn’t read the saved batch in this browser.");
    }
  }
  function receipt(rows) {
    try {
      let client=localStorage.getItem(clientKey);
      if(!client) {client=inv.newId();localStorage.setItem(clientKey,client);}
      const token=inv.newId();
      const ids=rows.filter(r=>r.state==="ready"||r.skipped||r.state==="empty").map(r=>r.id);
      attempts.push({token,ids});
      return {client,token};
    } catch { return; }
  }
  return {load,save,receipt,key,complete(){attempts=[];},get failed(){return failed;}};
};
