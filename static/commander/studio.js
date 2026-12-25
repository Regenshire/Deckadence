(() => {
"use strict";
const {escapeText:e, icon, join, number, card, portrait, mana, brackets, colors, layouts, sheets} = window.CommanderCards;
const host = document.getElementById("commander-studio");
const root = host.shadowRoot, $ = s => root.querySelector(s);
const app = $("#app"), modal = $("#modal");
const config = JSON.parse(document.getElementById("commander-options").textContent);
const params = new URLSearchParams(location.search);
const scoring = window.CommanderScoring;
const keyTemplate = $("#keyTemplate").content.querySelector(".scoring-key");
scoring.setAvailable(Boolean(keyTemplate.dataset.source));
let provider = scoring.read(), switching = false;
const providerName = () => scoring.names[provider];
function builderURL(id) {
  const url=new URL(host.dataset.builder.replace(/0$/,id),location.href);
  if (activeList()?.defaultProvider) {
    url.searchParams.set("commanderList",listID);
    scoring.save(provider,listID+"."+id);
  }
  return url.href;
}
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const check = (id,label,checked)=>`<label class="check"><input id="${id}" type="checkbox" ${checked?"checked":""}> ${label}</label>`;
const template = Object.hasOwn(config.templates,config.template) ? config.template :
  (config.templates["us-letter-vertical-9"] ? "us-letter-vertical-9" : Object.keys(config.templates)[0]);
const button = (action, label, symbol, style="") => `<button type="button" data-action="${action}" class="${style}" title="${label}">${icon(symbol)} ${label}</button>`;
const tiny = (action,title,symbol) => `<button type="button" class="plain tiny" title="${title}" aria-label="${title}" data-action="${action}">${icon(symbol)}</button>`;
const countText = n => n + (n===1 ? " deck" : " decks");

const opt = (v,t,selected) => `<option value="${e(v)}" ${String(v)===String(selected)?"selected":""}>${e(t)}</option>`;
const emptyFilters = () => ({query:"",color:"",bracket:"",type:"",sort:"",desc:false});
function toast(message) {
  $("#toast").textContent=message;
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>$("#toast").textContent="",3400);
}


const printSettings = {size:"letter",layout:"report",scope:"visible",page:0,template};
let filters = emptyFilters(), chosen = new Set(), mode = "library", deck, decks=[], polling, printing=false;
let drawPool = [], drawn, toastTimer;
const syncing = new Set();
const syncNotes = new Map();
let lists=[], libraryDecks=[];
let listID=params.get("list") || "";
if (!params.has("list") && !params.has("deck")) {
  try { listID=localStorage.getItem("commander.list") || ""; } catch {}
}
const activeList=()=>lists.find(l=>l.id===listID);
const destinationProvider=lid=>lid===listID?provider:lists.find(l=>l.id===lid)?.defaultProvider || scoring.read();
const listName=()=>activeList()?.name || "All Commander decks";
function listOptions(selected,allowAll=true) {
  return (allowAll?opt("","All Commander decks",selected):"") + join(lists,l=>opt(l.id,l.name,selected));
}
function destination() {
  return `<label>Import into<select id="destination">${listOptions(listID)}${opt("+","＋ Create a new list","")}</select></label>
    <label id="newListField" hidden>New list name<input id="newList" maxlength="80"></label>`;
}
function watchDestination() {
  $("#destination").onchange=()=>{
    const create=$("#destination").value==="+";
    $("#newListField").hidden=!create;
    $("#newList").required=create;
    if (create) $("#newList").focus();
  };
}
async function destinationID() {
  const value=$("#destination").value;
  if (value!=="+") return value;
  const result=await api("lists",{action:"create",name:$("#newList").value});
  lists.push({name:$("#newList").value,id:result.id,members:[],profiles:[]});
  $("#destination").innerHTML=listOptions(result.id);
  $("#destination").onchange();
  return result.id;
}
function rememberList(id) {
  listID=id;
  try { localStorage.setItem("commander.list",id); } catch {}
  const url=new URL(location.href);
  url.searchParams.delete("deck");
  url.searchParams.delete("view");
  if (id) url.searchParams.set("list",id);
  else url.searchParams.delete("list");
  history.replaceState(null,"",url);
}
function scopedDecks() {
  const list=activeList();
  if (!list) return libraryDecks;
  const ids=new Set(list.members);
  return libraryDecks.filter(d=>ids.has(d.id));
}
async function switchList(id,selected=[]) {
  await load({refresh:true,openList:id});
  rememberList(listID);
  filters=emptyFilters();
  chosen=new Set(selected);
  deck=decks.find(d=>chosen.has(d.id)) || decks[0];
  go("library");
}

function providerToggle() {
  return `<div class="scorers" role="group" aria-label="Scoring provider">
    ${join(Object.entries(scoring.names),([id,name])=>`<button type="button" data-provider="${id}"
      aria-pressed="${id===provider}" title="${id==="local"?"Calculate on this device from the cards in the deck":id==="arcmind"?"ArcMind stores analysis results":id==="scrycheck"?"ScryCheck can make decklists public":"Score with EDHPowerLevel"}">
      ${name}</button>`)}
  </div>`;
}

async function changeProvider(next) {
  if (switching || printing || next===provider) return;
  if (!scoring.allow(next)) return;
  switching=true;
  app.inert=true;
  try {
    await load({refresh:true,requested:next,onlyCurrent:mode==="print" && printSettings.scope==="current"});
    if (!activeList()?.defaultProvider) scoring.save(next);
    if (mode==="library") { filters.bracket=""; library(); }
    else { printSettings.page=0; printStudio(); }
  } catch(err) { toast(err.message); polling=setTimeout(poll,3000); }
  finally { app.inert=false; switching=false; }
  $(`[data-provider="${provider}"]`)?.focus({preventScroll:true});
}
function listBar() {
  const l=activeList();
  return `<div class="listbar">
    <label>${icon("layer-group")} <select id="list" aria-label="Deck list">${listOptions(listID)}</select></label>
    ${button("newList","New list","plus","plain text")}
    <span class="push"></span>
    ${l?.profiles.length ? button("sync","Refresh list","arrows-rotate","plain text"):""}
    ${tiny("manageList",l?"List settings":"Scoring settings","gear")}
  </div>`;
}
async function saveList(action,details={},message="List saved.") {
  try {
    const result=await api("lists",{action,list:listID,...details});
    await switchList(result.id);
    toast(message);
  } catch(err) {
    if (modal.open && $("#listError")) $("#listError").textContent=err.message;
    else toast(err.message);
  }
}
function confirmDefault(selected,previous="") {
  return !selected || selected===previous || scoring.allow(selected);
}
function defaultScoring(selected="") {
  return `<div id="defaultScoring">
    <label>Default scoring<select id="defaultProvider">
      ${opt("","Browser preference · "+scoring.names[scoring.read()],selected)}
      ${join(Object.entries(scoring.names),([id,name])=>opt(id,name,selected))}
    </select></label>
    <p class="hint">This list opens with the selected provider. You can switch scores temporarily above the library.</p>
  </div>`;
}
function newList() {
  const ids=selection().map(d=>d.id);
  dialog("New deck list",`<form id="listEditor" class="fields">
    ${field("List name","listName","",80)}
    ${defaultScoring()}
    ${ids.length?check("includeSelection","Include "+countText(ids.length)+" selected",true):""}
    <label>Moxfield profile URL (optional)<input id="profileURL" autocomplete="off" spellcheck="false" placeholder="https://moxfield.com/users/ExamplePlayer"></label>
    <p class="hint">A profile imports all public decks and lets you refresh this list later. Complete Commander decks are scored automatically.</p>
    <p id="listError" class="warn" role="alert"></p>
    <div class="actions end">${button("close","Cancel","xmark")}<button class="primary" type="submit">Create list</button></div>
  </form>`);
  $("#listEditor").onsubmit=async ev=>{
    ev.preventDefault();
    const defaultProvider=$("#defaultProvider").value;
    if (!confirmDefault(defaultProvider)) return;
    const url=$("#profileURL").value.trim();
    const submit=$("#listEditor [type=submit]");
    submit.disabled=true;
    try {
      const result=await api("lists",{action:"create",name:$("#listName").value,defaultProvider,ids:$("#includeSelection")?.checked?ids:[]});
      await switchList(result.id);
      if (url) await refreshLists([url],result.id);
      else toast("List created.");
    } catch(err) { submit.disabled=false; if ($("#listError")) $("#listError").textContent=err.message; }
  };
}
function manageList() {
  const l=activeList();
  const keySettings=`<details class="key-settings" ${l?"":"open"}>
    <summary>${icon("key")} Scoring API key</summary><div id="keyPanel" class="fields"></div>
  </details>`;
  if (!l) {
    dialog("Scoring settings",keySettings);
    setupKey();
    return;
  }
  dialog("List settings",`<form id="listEditor" class="fields">
    ${field("List name","listName",l.name,80)}
    ${defaultScoring(l.defaultProvider)}
    ${l.profiles.length?`<h3>Refresh sources</h3>${join(l.profiles,user=>`<div class="details">${e(user)} <button type="button" data-unlink="${e(user)}" class="plain text">Unlink profile</button></div>`)}`:""}
    <p class="hint">Unlinking a profile stops future updates from it. Removing a list keeps its decks in Deck Builder.</p>
    <p id="listError" class="warn" role="alert"></p>
    <div class="actions end">${button("deleteList","Delete list","trash","plain warn")}<span class="push"></span>
    ${button("close","Cancel","xmark")}<button class="primary" type="submit">Save</button></div>
  </form>${keySettings}`);
  setupKey();
  $("#listEditor").onsubmit=ev=>{
    ev.preventDefault();
    const defaultProvider=$("#defaultProvider").value;
    if (!confirmDefault(defaultProvider,l.defaultProvider)) return;
    const changes={name:$("#listName").value};
    if (defaultProvider!==l.defaultProvider) changes.defaultProvider=defaultProvider;
    saveList("rename",changes,"List settings saved.");
  };
  root.querySelectorAll("[data-unlink]").forEach(b=>b.onclick=()=>saveList("unlink",{owner:b.dataset.unlink},"Profile unlinked."));
}
function setupKey() {
  const panel=keyTemplate.cloneNode(true);
  $("#keyPanel").replaceChildren(panel);
  scoring.bindKey(panel,keyChanged);
}
function keyChanged(keySource) {
  keyTemplate.dataset.source=keySource;
  if (!keySource) {
    for (const l of lists) if (l.defaultProvider==="scrycheck") l.defaultProvider="";
  }
  const select=$("#defaultProvider");
  if (select) $("#defaultScoring").outerHTML=defaultScoring(select.value);
  const redraw=()=>{
    if (mode==="library") library();
    else if (!printing) printStudio();
    if (modal.open && $("#scoreComparison")) source();
  };
  if (!keySource && provider==="scrycheck") {
    provider=activeList()?.defaultProvider || scoring.read();
    load().then(redraw).catch(err=>toast(err.message));
  } else redraw();
}
scoring.onKeyChange(value=>{
  keyChanged(value);
  if ($("#keyPanel")) setupKey();
});
modal.addEventListener("close",()=>{
  const input=$("#keyPanel input");
  if (input) input.value="";
});
function addToList() {
  if (!lists.length) return newList();
  const ids=selection().map(d=>d.id);
  dialog("Add to list",`<form id="chooseList" class="fields">
    <label>Destination for ${countText(ids.length)}<select id="target">${listOptions("",false)}</select></label>
    <p id="listError" class="warn" role="alert"></p>
    <div class="actions end">${button("newList","New list","plus")}<button class="primary" type="submit">Add to list</button></div>
  </form>`);
  $("#chooseList").onsubmit=ev=>{ev.preventDefault();saveList("add",{list:$("#target").value,ids},"Decks added.");};
}
async function refreshLists(urls,lid) {
  dialog("Refresh deck list",`<div class="fields">${icon("spinner fa-spin")} Finding public decks…</div>`);
  const guard=modal.firstElementChild;
  try {
    const tasks=[];
    for (const url of urls) {
      const result=await api("moxfield/profile",{url});
      tasks.push(...result.decks.map(d=>({...d,url})));
    }
    if (!modal.open || !guard.isConnected) return;
    if (!tasks.length) throw new Error("No public decks were found.");
    await importAll(lists.find(l=>l.id===lid)?.name || "Commander decks",lid,tasks);
  } catch(err) {
    if (modal.open && guard.isConnected) dialog("Refresh failed",`<div class="fields">${e(err.message)}${button("bulk","Bulk Import","file-import")}</div>`);
  }
}
async function api(route,data={}) {
  const response=await fetch(host.dataset.url+"/"+route,{
    method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({provider,...data})
  });
  if (!response.ok) {
    const message=(await response.json().catch(()=>({}))).error || "Deckadence could not complete the request.";
    throw Object.assign(new Error(message),{status:response.status});
  }
  return response.json();
}

async function load({refresh=false,requested=provider,onlyCurrent=false,openList}={}) {
  clearTimeout(polling);
  const opening=openList!==undefined;
  const target=openList ?? listID;
  const response=await api("library",{refresh,provider:opening?scoring.read():requested,list:target,
    useListDefault:opening,current:deck?.id || params.get("deck"),onlyCurrent});
  if (!opening && (target!==listID || (requested!==provider && !switching))) return;
  clearTimeout(polling);
  provider=response.provider || requested;
  listID=target;
  const current=deck?.id || params.get("deck");
  lists=response.lists;
  libraryDecks=response.decks;
  if (!activeList()) listID="";
  decks=scopedDecks();
  deck=decks.find(d=>d.id===current) || decks[0];
  if (decks.some(d=>d.pending)) polling=setTimeout(poll,3000);
}
async function poll() {
  try {
    await load();
    if (!deck) go("library");
    else if (mode==="print" && !printing) printPreview();
    else if (mode==="library") {
      libraryRows();
      if (modal.open && modal.classList.contains("focus") && $("#modal [data-action=one]")) actions.expand();
      if (modal.open && $("#scoreComparison")) source();
    }
  } catch { polling=setTimeout(poll,7000); }
}
async function start() {
  try {
    await load({refresh:true,openList:listID,onlyCurrent:params.has("deck")});
    modal.close();
    if (params.get("deck") && deck?.id!==params.get("deck")) {
      toast("This deck is no longer an active Commander deck.");
    } else if (params.get("view")==="print" && deck) {
      startPrint(true); return;
    }
    library();
    if (params.get("deck") && matchMedia("(max-width: 960px)").matches && deck) actions.expand();
  } catch (error) {
    app.innerHTML=`<div class="empty">${e(error.message)} ${button("reload","Try again","rotate")}</div>`;
  }
}
function reportStatus(d) {
  if (d.pending) return `${icon("spinner fa-spin")} Getting ${providerName()} report…`;
  if (d.error) return `<span class="warn">${e(d.error)} ${d.scores.checked?"Showing last verified report.":""}</span>`;
  if (d.scores.checked) return `<span class="ok">${icon("circle-check")}</span> ${providerName()} · ${new Date(d.scores.checked).toLocaleDateString()}`;
  if (!d.eligible) return `${d.count} / 100 cards · Set a commander and complete the deck to score it.`;
  return "Waiting for a verified report.";
}
function go(view) {
  modal.close();
  mode=view;
  if (mode==="library") library();
  else printStudio();
  window.scrollTo(0,0);
}
function notesButton(d) {
  const label=(d.notes?"Edit notes":"Add notes")+" and bracket override · "+e(d.name);
  return `<button type="button" class="plain tiny ${d.notes?"has-notes":""}" data-notes="${d.id}"
    aria-label="${label}" title="${label}">${icon("note-sticky")}</button>`;
}
function syncButton(d,compact=false) {
  if (!d.moxfieldLinked) return "";
  const busy=syncing.has(d.id);
  const label=busy?"Syncing…":"Sync from Moxfield";
  const message=syncNotes.get(d.id);
  return `<button type="button" class="${compact?"plain tiny row-sync":"sync-deck"}"
    data-sync="${d.id}" ${busy?"disabled":""} aria-label="${label} · ${e(d.name)}"
    title="Sync ${e(d.name)} from Moxfield. Changed imports replace the local cards and deck name.">
    ${icon(busy?"spinner fa-spin":"arrows-rotate")}${compact?"":label}</button>
    ${!compact && message ? `<div class="status ${message.error?"warn":""}" role="status">${e(message.text)}</div>` : ""}`;
}
async function syncDeck(id) {
  const original=decks.find(d=>d.id===id);
  if (!original?.moxfieldLinked || syncing.has(id)) return;
  deck=original;
  syncing.add(id);
  syncNotes.delete(id);
  libraryRows();
  if (modal.open) actions.expand();
  let message;
  try {
    const result=await api(id+"/sync");
    await load();
    const name=result.deck?.name || original.name;
    message={text:!result.deck ? "Synced. This deck is now in Manage Decks." :
      result.status==="unchanged" ? "No changes on Moxfield." : `Synced “${name}” from Moxfield.`};
    if (deck?.id===id && !visible().includes(deck)) filters=emptyFilters();
  } catch(err) {
    message={text:"Could not sync “"+original.name+"”. "+err.message,error:true};
  } finally {
    syncing.delete(id);
  }
  syncNotes.set(id,message);
  const expanded=modal.open && $(`#modal [data-sync="${id}"]`);
  if (mode==="library") {
    library();
    if (expanded) {
      if (deck?.id===id) actions.expand();
      else modal.close();
    }
  } else if (!printing && deck) printPreview();
  if (!modal.open) toast(message.text);
}
function analysisLink(d,full=false) {
  if (!d?.eligible || d.provider==="local") return "";
  const name=scoring.names[d.provider];
  const edh=d.provider==="edh";
  const url=edh?`${host.dataset.url}/${d.id}/edh/${d.version}`:d.analysisUrl;
  const label=full?"View on "+name:name;
  const title=edh?"Run EDHPowerLevel with the current deck in a new tab":
    url?`Open the saved ${name} analysis in a new tab`:`Get a fresh ${name} analysis and open it in a new tab`;
  const attributes=`class="button plain text" title="${title}" aria-label="${title}"`;
  const body=`${label} ${icon("arrow-up-right-from-square")}`;
  return url?`<a ${attributes} href="${e(url)}" target="_blank" rel="noopener noreferrer">${body}</a>`:
    `<button type="button" ${attributes} data-action="openAnalysis">${body}</button>`;
}
async function openAnalysis() {
  const selected=deck, name=providerName();
  const tab=window.open("about:blank","_blank");
  if (!tab) {
    window.alert("Allow pop-ups for Deckadence to open the analysis.");
    return;
  }
  tab.opener=null;
  tab.document.title=name+" · Deckadence";
  tab.document.body.textContent=`Preparing the ${name} report for ${selected.name}…`;
  const request={provider:selected.provider,linkVersion:selected.version,refresh:true};
  try {
    while (!tab.closed) {
      const {deck:result}=await api(selected.id,request);
      if (result.analysisUrl) {
        tab.location.replace(result.analysisUrl);
        return;
      }
      if (!result.pending) throw new Error(result.error || name+" did not return a report link.");
      request.refresh=false;
      await delay(2000);
    }
  } catch(err) {
    if (!tab.closed) tab.document.body.textContent=err.message;
  } finally {
    if (provider===selected.provider && mode==="library") poll();
  }
}
function cardActions() {
  return `${syncButton(deck)}
    ${button("deckAnalysis","Deck Analysis","chart-simple","deck-analysis-button")}
    <div class="card-actions">${button("builder","Open in Builder","hammer")}${button("one","Print Card","print","primary")}</div>
    <div class="details report-links">
      ${button("edit","Strategy &amp; tag","pen","plain text")}
      ${button("source","Score details","circle-info","plain text")}
      ${analysisLink(deck)}
      ${deck.moxfieldUrl ? `<a class="button plain text" href="${e(deck.moxfieldUrl)}" target="_blank" rel="noopener noreferrer"
        title="Open this deck on Moxfield in a new tab" aria-label="Open ${e(deck.name)} on Moxfield in a new tab">Moxfield ${icon("arrow-up-right-from-square")}</a>` : ""}
    </div>`;
}
function editNotes(d) {
  if (!d) return;
  const automatic=`Automatic · ${providerName()}${d.scores.bracket ? " · Bracket "+d.scores.bracket : ""}`;
  dialog("Deck notes &amp; bracket",`<form id="annotations" class="fields">
    <h3>${e(d.name)}</h3>
    <label>Deck notes<textarea name="notes" rows="5" maxlength="4000" placeholder="Card swaps to try, playtest results, or reminders…"></textarea></label>
    <p class="hint">Notes stay in Deckadence and never appear on printouts.</p>
    <label>Bracket override<select name="bracketOverride">
      ${opt("",automatic,d.bracketOverride??"")}
      ${join(brackets.slice(1),(name,i)=>opt(i+1,`${i+1} · ${name}`,d.bracketOverride))}
    </select></label>
    <p class="hint">A manual bracket applies across providers until you choose Automatic. Score details keeps each provider’s original rating.</p>
    <div class="warn" role="alert"></div>
    <div class="actions end">${button("close","Cancel","xmark")}<button class="primary" type="submit">Save changes</button></div>
  </form>`);
  const form=$("#annotations");
  const {notes,bracketOverride}=form.elements;
  notes.value=d.notes;
  notes.focus();
  form.onsubmit=async event=>{
    event.preventDefault();
    const override=bracketOverride.value ? Number(bracketOverride.value) : null;
    const changes={};
    if (notes.value!==d.notes) changes.notes=notes.value;
    if (override!==d.bracketOverride) changes.bracketOverride=override;
    if (!Object.keys(changes).length) { modal.close(); return; }
    const save=form.querySelector("[type=submit]");
    save.disabled=true;
    try {
      const {deck:saved}=await api(d.id,changes);
      await load();
      if (!modal.open || !form.isConnected) return;
      deck=decks.find(item=>item.id===d.id) || deck;
      if (filters.bracket && String(saved.bracket || 0)!==filters.bracket) {
        filters.bracket=$("#bracket").value="";
      }
      modal.close();
      libraryRows();
      $(".row.current")?.scrollIntoView({block:"nearest"});
      toast("Deck settings saved.");
    } catch (err) {
      form.querySelector(".warn").textContent=err.message;
      save.disabled=false;
    }
  };
}
function editCard() {
  const original=deck;
  const tags=new Set(["Upgraded","Precon",...libraryDecks.map(d=>d.tag).filter(Boolean)]);
  dialog("Edit strategy &amp; tag",`<form id="edit" class="fields">
    <h3>${e(deck.name)}</h3>
    <label>Report card tag (optional)
      <input id="reportTag" list="reportTags" maxlength="40" value="${e(deck.tag)}" placeholder="Upgraded, Precon or your own tag">
    </label>
    <datalist id="reportTags">${join([...tags],tag=>`<option value="${e(tag)}"></option>`)}</datalist>
    ${field("Strategy type","strategy",deck.type,25,false)}
    <label>Game plan<textarea id="plan" rows="4" maxlength="164" placeholder="Give the next player a quick game plan.">${e(deck.plan)}</textarea></label>
    <div class="warn" role="alert"></div>
    <div class="actions end">${button("close","Cancel","xmark")}<button class="primary" type="submit">Save changes</button></div>
  </form>`);
  const form=$("#edit");
  form.onsubmit=async event=>{
    event.preventDefault();
    const tag=$("#reportTag").value.trim(), strategy=$("#strategy").value, plan=$("#plan").value;
    const changes={};
    if (tag!==(original.tag || "")) changes.tag=tag;
    if (strategy!==original.type || plan!==original.plan) Object.assign(changes,{strategy,plan});
    if (!Object.keys(changes).length) { modal.close(); return; }
    const save=form.querySelector("[type=submit]");
    save.disabled=true;
    try {
      await api(original.id,changes);
      if ("strategy" in changes) filters.type="";
      await load();
      if (!modal.open || !form.isConnected) return;
      go("library");
      toast("Report card saved.");
    } catch (err) {
      form.querySelector(".warn").textContent=err.message;
      save.disabled=false;
    }
  };
}
function restrictionNotes(title,items) {
  if (!Array.isArray(items) || !items.length) return "";
  return `<div class="reasons"><b>${e(title)}</b><ul>${join(items,reason=>`<li>${e(reason)}</li>`)}</ul></div>`;
}
function scoreNotes(s) {
  if (provider==="local") return `<p>Deckadence calculates power on this device. The local model uses speed (34%), consistency (28%), interaction (19%) and win conditions (19%). Resilience is reported separately.</p>
    ${restrictionNotes("Bracket "+s.bracket,s.restrictions)}
    <p class="hint">This experimental score uses EDHREC rank, card roles, mana costs and combo matches. The weighted total is scaled using 29 reference decks. The current deck is scored offline.</p>`;
  if (provider==="scrycheck") return `<p>ScryCheck rates five traits out of 100. Submitted decklists can be public.</p>
    ${s.low!=null && s.high!=null?`<p>Power interval ${number(s.low)}–${number(s.high)}</p>`:""}
    ${s.winSpeed?`<p>Win speed · ${e(s.winSpeed)}</p>`:""}
    ${s.explanation?`<p class="hint">${e(s.explanation)}</p>`:""}`;
  if (provider==="arcmind") return `<p>ArcMind scores five traits out of 10 and assigns a final bracket.</p>
    ${s.scoreBracket && s.restrictionBracket?`<p class="bracket-notes">By power <b>B${s.scoreBracket}</b> · By restrictions <b>B${s.restrictionBracket}</b> · Final <b>B${s.bracket}</b></p>`:""}
    ${restrictionNotes("ArcMind flagged these rules for Bracket "+s.scoreBracket,s.restrictions)}
    <p>On ArcMind, select a lower bracket number to see which rules and cards it flags.</p>
    <p class="hint">ArcMind stores analysis results. Deckadence checks for a new report after seven days or when the deck changes.</p>`;
  return `${s.minimumBracket && s.recommendedBracket?`<p class="bracket-notes">Minimum <b>B${s.minimumBracket}</b> · Recommended <b>B${s.recommendedBracket}</b></p>`:""}
    ${restrictionNotes("EDHPowerLevel bracket details",s.restrictions)}
    <p>Open <b>Your Bracket Details</b> on EDHPowerLevel to review its requirements. Power and efficiency are out of 10. Score is out of 1,000.</p>`;
}
function source() {
  dialog("Score details",`<div id="scoreComparison" class="fields">
    <h3>${e(deck?.name || "Automatic scoring")}</h3>
    ${deck?`<table class="compared"><thead><tr><th>Provider</th><th>Power</th><th>Bracket</th><th>Checked</th></tr></thead>
      <tbody>${join(Object.entries(scoring.names),([id,name])=>{
        const s=deck.comparison[id];
        return `<tr class="${id===provider?"active":""}"><th>${name}</th><td>${number(s?.power)}</td><td>${s?.bracket??"—"}</td>
          <td>${s?new Date(s.checked).toLocaleDateString():"—"}</td></tr>`;
      })}</tbody></table>`:""}
    ${deck?.bracketOverride ? `<p class="bracket-notes">Your override · <b>Bracket ${deck.bracketOverride} · ${brackets[deck.bracketOverride]}</b></p>` : ""}
    ${deck ? button("notes","Deck notes &amp; bracket override","note-sticky","plain text") : ""}
    ${deck ? `<div class="status">${reportStatus(deck)}</div>` : ""}
    ${analysisLink(deck,true)}
    ${deck?.eligible && provider==="edh" ? '<p class="hint">The link runs a new analysis of the current list. The decklist is included in the provider URL.</p>' :
      deck?.eligible && provider!=="local" && !deck.analysisUrl ? '<p class="hint">There is no saved link yet. Opening this report requests the latest analysis for just this deck.</p>' : ""}
    ${scoreNotes(deck?.scores || {})}
    <p class="hint">Choose a provider above the library to score complete 100-card decks. External scoring sends commander and main deck card names and quantities. A dash means no verified result for this deck version.</p>
    ${deck?.eligible && !deck.pending ? button("refresh","Refresh "+providerName(),"rotate","primary") : ""}
  </div>`);
}
function importDeck(bulk=false) {
  dialog(bulk?"Bulk Import":"Import Deck",`<form id="importer" class="fields">
    ${destination()}
    <label>${bulk?"Moxfield profile URL":"Moxfield deck URL"}
      <input required id="url" autocomplete="off" spellcheck="false" type="text" maxlength="512" placeholder="https://moxfield.com/${bulk?"users/ExamplePlayer":"decks/…"}" autofocus></label>
    <p>${bulk?"Import every public deck from this profile. ":""}Changed Moxfield decks replace the cards in matching entries. New decks are added. Other formats are available in <a href="${host.dataset.manage}">Manage Decks</a>.</p>
    <p class="hint">Deckadence saves decks automatically. ${provider==="local"?"Complete Commander decks are scored locally.":`Complete Commander lists are sent to ${providerName()} for scoring.`} Portraits load from Scryfall.</p>
    <div class="warn" role="alert"></div>
    <div class="actions end">${bulk ? button("close","Cancel","xmark") : button("paste","Paste a list","paste")}
      <button class="primary" type="submit">${icon("file-import")} ${bulk?"Import all decks":"Import & open in Builder"}</button></div></form>`);
  const form=$("#importer");
  watchDestination();
  form.onsubmit=async ev=>{
    ev.preventDefault();
    const url=$("#url").value.trim();
    const submit=form.querySelector("[type=submit]");
    submit.disabled=true;
    submit.textContent=bulk?"Finding public decks…":"Importing…";
    try {
      const lid=await destinationID();
      if (!bulk) {
        const result=await api("moxfield/deck",{url,list:lid,provider:destinationProvider(lid)});
        provider=result.deck?.provider || provider;
        rememberList(lid);
        if (modal.open && form.isConnected) location.href=builderURL(result.id);
        else {await load();libraryRows();}
        return;
      }
      const {owner,decks:lists}=await api("moxfield/profile",{url});
      if (!lists.length) throw new Error("No public decks were found for this profile.");
      if (modal.open && form.isConnected) await importAll(owner,lid,lists.map(item=>({...item,url})));
    } catch (err) {
      form.querySelector(".warn").textContent=err.message;
      submit.disabled=false;
      submit.textContent="Try again";
    }
  };
}
let bulkInProgress=false;
async function importAll(owner,lid,tasks) {
  bulkInProgress=true;
  const failed=[], imported=[];
  let created=0, updated=0, unchanged=0, nonCommander=0, stopped=false;
  dialog(`Importing ${e(owner)}`,`<div class="fields"><strong id="progress"></strong>
    <progress max="${tasks.length}" value="0"></progress><div id="task"></div>
    <p class="hint">Keep this page open. You can stop and use this link again to import the remaining decks.</p>
    <button type="button" id="stop">Stop after this deck</button></div>`);
  const stop=$("#stop");
  stop.onclick=()=>{stopped=true;stop.disabled=true;stop.textContent="Stopping…";};
  modal.oncancel=ev=>{ev.preventDefault();stop.click();};
  try {
    for (const [index,item] of tasks.entries()) {
      if (stopped) break;
      $("#progress").textContent=`Deck ${index+1} of ${tasks.length} · ${created} added · ${updated} updated · ${unchanged} unchanged`;
      $("#task").textContent=item.name;
      try {
        const r=await api("moxfield/deck",{url:item.url,publicId:item.publicId,list:lid,provider:destinationProvider(lid)});
        if (r.created) created++; else if (r.status==="updated") updated++; else unchanged++;
        if (r.deck) imported.push(r.deck.id); else nonCommander++;
      } catch (err) {
        failed.push([item.name,err.message]);
        if (err.status===429) stopped=true;
      }
      $("progress").value=index+1;
      if (!stopped) await delay(180);
    }
    await switchList(lid,lid?[]:imported);
    dialog(stopped?"Import stopped":"Bulk import finished",`<div class="fields">
      <h3>${created} added · ${updated} updated · ${unchanged} unchanged · ${failed.length} failed</h3>
      <p>${countText(imported.length)} matched in ${e(listName())}.${nonCommander?` ${countText(nonCommander)} in other formats can be opened in Manage Decks.`:""}</p>
      ${join(failed,([name,err])=>`<p class="warn">${e(name)} · ${e(err)}</p>`)}
      <div class="actions end"><a class="button" href="${host.dataset.manage}">Manage Decks</a>
      ${stopped||failed.length ? button("retry","Retry remaining","rotate"):""}${button("close","Done","check","primary")}</div></div>`);
    const retry=$("[data-action=retry]");
    if (retry) retry.onclick=()=>importAll(owner,lid,tasks);
  } catch (err) {
    dialog("Import interrupted",`<div class="fields"><p>${e(err.message)}</p>
      <p>Saved decks are safe. Reopen the profile to import the remaining decks.</p>${button("reload","Reload library","rotate","primary")}</div>`);
  } finally {
    modal.oncancel=null;
    bulkInProgress=false;
  }
}
function visible() {
  const q=filters.query.toLowerCase().trim();
  const rows=decks.filter(d=>(d.name+" "+d.commander+" "+d.type+" "+(d.tag || "")).toLowerCase().includes(q) &&
    (!filters.color || d.identity.includes(filters.color)) &&
    (!filters.bracket || String(d.bracket || 0)===filters.bracket) &&
    (!filters.type || d.type===filters.type));
  const k=filters.sort;
  if (k) rows.sort((a,b)=>(filters.desc?-1:1)*(k==="power" ? (a.scores.power || 0)-(b.scores.power || 0) :
    k==="bracket" ? (a.bracket || 0)-(b.bracket || 0) : a[k].localeCompare(b[k])));
  return rows;
}
const selection = () => visible().filter(d=>chosen.has(d.id));
const scopeDecks = scope => scope==="current" ? [deck] : scope==="all" ? decks : scope==="selected" ? selection() : visible();
function library() {
  app.innerHTML=`<div class="titlebar"><div><h1>Commander Decks <span class="amount">${decks.length}</span></h1></div>
    <div class="actions">${button("bulk","Bulk Import","layer-group")}${button("import","Import Deck","file-import")}${button("draw","Random Draw","dice","violet")}${button("print","Print Decks","print","primary")}</div></div>
    <div class="scorebar"><span>${icon("gauge-high")} Scoring</span>${providerToggle()}
      ${provider==="scrycheck"?'<span class="warn">Submitted decks can be public</span>':""}</div>
    <div class="workspace"><section class="panel library">
      ${listBar()}
      <div class="filters"><label class="search">${icon("magnifying-glass")}<input type="search" id="query" placeholder="Search decks, commanders or tags" aria-label="Search decks, commanders or tags" value="${e(filters.query)}"></label>
      <select id="color" aria-label="Filter colors"><option value="">All colors</option>${join(Object.entries(colors),([v,t])=>opt(v,t,filters.color))}</select>
      <select id="bracket" aria-label="Filter brackets"><option value="">All brackets</option>${join(brackets,(t,i)=>opt(i,i ? i+" · "+t:t,filters.bracket))}</select>
      <select id="type" aria-label="Filter strategies"><option value="">All strategies</option>${join([...new Set(decks.map(d=>d.type).filter(Boolean))].sort(),t=>opt(t,t,filters.type))}</select></div>
      <div id="rows"></div>
    </section><aside id="preview" class="panel"></aside></div>`;
  libraryRows();
}
function libraryRows() {
  const rows=visible();
  if (rows.length && !rows.includes(deck)) deck=rows[0];
  const amount=selection().length;
  const sortHeading=(field,label)=>`<button class="plain" data-sort="${field}">${label} ${filters.sort===field?icon(filters.desc?"arrow-down":"arrow-up"):""}</button>`;
  const scroll=$(".entries")?.scrollTop || 0;
  $("#rows").innerHTML=`<div class="row header"><input type="checkbox" id="all" aria-label="Select visible decks" ${amount && amount===rows.length?"checked":""} ${!rows.length?"disabled":""}>
    <div class="cells">${sortHeading("name","Deck / Commander")}<span>Colors</span>${sortHeading("type","Strategy")}${sortHeading("bracket","Bracket")}${sortHeading("power","Power")}</div></div>
    <div class="entries">${join(rows,d=>`<div class="row ${deck===d?"current":""}">
      <input type="checkbox" data-pick="${d.id}" aria-label="Select ${e(d.name)}" ${chosen.has(d.id)?"checked":""}>
      <button class="plain cells" data-deck="${d.id}" title="${e(d.name)}" aria-pressed="${deck===d}">
        <span class="who">${portrait(d)}<span><b>${e(d.name)}</b><small>${e(d.commander)}${d.tag ? " · "+e(d.tag) : ""}</small></span></span>
        ${mana(d.identity)}<span class="strategy">${e(d.type || "—")}</span>
        <span class="grade b${d.bracket||0}" title="${d.bracketOverride?"Override · ":""}${brackets[d.bracket||0]}">${d.bracket||"—"}${d.bracketOverride?icon("pen"):""}</span>
        <span class="power">${d.pending ? icon("spinner fa-spin") : number(d.scores.power)}</span>
      </button>
      <div class="row-actions">${notesButton(d)}${syncButton(d,true)}</div>
    </div>`) || `<div class="empty">${decks.length? `No decks match these filters. ${button("reset","Clear filters","xmark")}`:`Import a Moxfield profile or add a deck to begin. ${button("bulk","Bulk Import","layer-group")}`}</div>`}</div>
    <footer><span>${amount?countText(amount)+" selected":rows.length+" of "+countText(decks.length)}</span>
    ${amount ? button("addToList","Add to list","layer-group","plain text"):""}
    ${amount && listID ? button("removeFromList","Remove from list","minus","plain text"):""}
    ${amount ? button("clear","Clear selection","xmark","plain text"):""}
    ${Object.values(filters).some(Boolean) ? button("reset","Reset filters","rotate-left","plain text"):""}
    <span class="push"></span>${button("source",providerName(),"circle-info","plain")}</footer>`;
  $(".entries").scrollTop=scroll;
  $("#all").indeterminate=amount>0 && amount<rows.length;
  $('[data-action="draw"]').disabled=!rows.length;
  $(".titlebar [data-action=print]").disabled=!rows.length;
  $("#preview").innerHTML=rows.length ? `<div class="panel-head"><h2>${icon("id-card")} Report Card</h2><div class="actions">
    ${notesButton(deck)}${tiny("prev","Previous deck","chevron-left")}${tiny("next","Next deck","chevron-right")}${tiny("expand","Enlarge report","expand")}</div></div>
    <div class="stage">${card(deck)}</div>
    ${cardActions()}
    ${deck.error || deck.pending || !deck.eligible?`<div class="status">${reportStatus(deck)}</div>`:""}` : `<div class="empty">Choose a deck to see its report.</div>`;
}

function field(label,id,value,limit=60,required=true) {
  return `<label>${label}<input id="${id}" maxlength="${limit}" value="${e(value)}" ${required?"required":""}></label>`;
}
function dialog(title,body,style="") {
  modal.className=style;
  modal.innerHTML=`<div class="panel-head"><h2 id="dialog-title">${title}</h2>${tiny("close","Close","xmark")}</div>${body}`;
  if (!modal.open) modal.showModal();
}
function draw(reset=false) {
  if (reset) drawPool=selection().length?selection():visible();
  if (!drawPool.length) return;
  drawn=drawPool.splice(Math.floor(Math.random()*drawPool.length),1)[0];
  dialog(`${icon("dice")} Random Draw`,`<div class="stage">${card(drawn)}</div>
    <div class="status">${countText(drawPool.length)} left · No repeats</div>
    <div class="card-actions">${button("pick","Open deck","layer-group")}
    ${drawPool.length?button("again","Draw again","dice","violet"):button("draw","Reshuffle","shuffle","violet")}</div>`,"focus");
}

function startPrint(single) {
  printSettings.scope=single ? "current" : selection().length?"selected":visible().length?"visible":"all";
  if (single) printSettings.layout="report";
  printSettings.page=0;
  go("print");
}
function navigate(step) {
  const rows=visible();
  deck=rows[(rows.indexOf(deck)+step+rows.length)%rows.length];
  libraryRows();
  $(".row.current")?.scrollIntoView({block:"nearest"});
}

function printStudio() {
  const s=printSettings, t=config.templates[s.template], roster=s.layout==="roster";
  app.innerHTML=`<div class="titlebar"><h1>Print Studio</h1><div class="actions">${button("library","Deck Library","arrow-left")}${button("send","Print / Export","print","primary")}</div></div>
    <div class="print-grid">
      <section class="panel fields">
      <h2>Scoring</h2>${providerToggle()}
      <h2>Print layout</h2><div class="formats">${join(Object.entries(layouts),([key,[title,sub,symbol]])=>
        `<button class="format" data-layout="${key}" aria-pressed="${s.layout===key}">${icon(symbol)}<span>${title}<small>${key!=="roster" && t ? t.trim.join(" × ")+" mm" : sub}</small></span></button>`)}</div>
      <label>Include<select id="scope">${join([["current",deck.name],["selected","Selected"],["visible",listID?"Filtered list":"Filtered library"],["all",listName()]],([k,t])=>
        scopeDecks(k).length && !(k==="visible" && visible().length===decks.length && s.scope!==k) ? opt(k,t+" ("+scopeDecks(k).length+")",s.scope):"")}</select></label>
      ${roster ? `<label>Paper size<select id="size">${opt("letter","US Letter",s.size)}${opt("a4","A4",s.size)}</select></label>` :
       t?`<div><h2>${e(t.name)}</h2><p class="hint">${t.trim.join(" × ")} mm trim · ${t.slots.length} per sheet</p></div>
       ${t.trim[0]!==63 || t.trim[1]!==88 ? `<span class="warn">Choose a 63 × 88 mm layout for standard MTG trim.</span>` : ""}
       ${button("printOptions","Print settings","gear")}`:"No card templates installed."}
      <p class="hint">Print at actual size (100%). ${roster?"":"Preview shows the trimmed cards. Deckadence uses the selected template for bleed and cut marks."}</p>
      <p id="printStatus" class="hint" role="status"></p>
      </section>
      <section class="panel proof"><div class="panel-head"><h2>Layout preview</h2><div id="paging" class="actions"></div></div><div id="proof"></div></section>
    </div>`;
  printPreview();
}
function printPreview() {
  const s=printSettings, t=config.templates[s.template], rows=scopeDecks(s.scope);
  const pages=t || s.layout==="roster" ? sheets(rows,s,t) : [];
  s.page=Math.max(0,Math.min(s.page,pages.length-1));
  $("#paging").innerHTML=`${pages.length>1?tiny("pgprev","Previous sheet","chevron-left"):""}${pages.length?"Sheet "+(s.page+1)+" of "+pages.length:"No decks"}${pages.length>1?tiny("pgnext","Next sheet","chevron-right"):""}`;
  $("#proof").innerHTML=pages[s.page] || "";
  const pending=rows.filter(d=>d.pending).length;
  const missing=rows.filter(d=>!d.scores.checked).length;
  $("#printStatus").textContent=printing?"Preparing PDF…":s.layout==="back"?"":missing?
    `${missing} without a ${providerName()} score${pending?` (${pending} pending)`:""}. Missing ratings print as dashes.`:
    pending?`${pending} pending. Printing now uses the latest verified scores.`:"";
  $("[data-action=send]").disabled=printing || !pages.length;
}
const paper=document.getElementById("printExportPrintTemplate");
paper.addEventListener("change",()=>{
  printSettings.template=paper.value;
  printSettings.page=0;
  if (mode==="print") printStudio();
});
const printModal=window.iMomirPrintExportModal.init({
  printUrl:host.dataset.url+"/print",
  onVisibilityChange(visible) {
    host.inert=visible;
    if (visible) document.getElementById("printExportPrintButton").focus();
    else $('[data-action="send"]')?.focus({preventScroll:true});
  },
  onWorkingChange(working) {
    printing=working;
    if (mode==="print") printPreview();
  }
});
document.addEventListener("keydown",event=>{
  if (event.key==="Escape" && printModal.isOpen() && !event.defaultPrevented &&
      document.getElementById("printExportModal").contains(event.target)) printModal.close();
});
function send(options=false) {
  if (printing) return;
  const {layout,scope,size}=printSettings, roster=layout==="roster";
  const ids=scopeDecks(scope).map(d=>d.id);
  if (!ids.length) return;
  const toggle=document.getElementById("printExportSettingsToggle");
  printModal.open({
    subtitle:[layouts[layout][0],countText(ids.length),layout==="back"?"":providerName(),roster?size.toUpperCase():""].filter(Boolean).join(" · "),
    extraFormFields:{layout,size,ids,provider},
    beforeOpen() {
      paper.value=printSettings.template;
      const form=paper.form;
      toggle.classList.toggle("hidden",roster);
      if (roster) form.querySelector('[type=checkbox][name=silhouette_registration_marks]').checked=false;
      const backs=form.querySelector('[type=checkbox][name=print_card_backs]');
      backs.disabled=layout==="back";
      if (backs.disabled) backs.checked=false;
    }
  });
  if (options && !roster) toggle.click();
}
const deckAnalysis=window.DeckAnalysis.init({
  onUpgrade:()=>load(),
  getDeckId:()=>deck.id,
  getProvider:()=>provider,
  openBuilder:id=>{ location.href=builderURL(id); },
  selectInBuilder(id,selection){
    try{
      sessionStorage.setItem('deckadence.lab.'+id,JSON.stringify(selection));
      location.href=builderURL(id)+'#bracket-lab';
    }catch{toast('Enable tab storage to carry the selection into Deck Builder.')}
  }
});
const actions={
  deckAnalysis:()=>deckAnalysis.open(),
  newList,manageList,addToList,openAnalysis,
  removeFromList:()=>saveList("remove",{ids:selection().map(d=>d.id)},"Removed from list. Decks kept in Deck Builder."),
  sync:()=>refreshLists(activeList().profiles.map(owner=>"https://moxfield.com/users/"+encodeURIComponent(owner)),listID),
  deleteList:()=>dialog("Delete list?",`<div class="fields">
    <p>Delete “${e(listName())}” and its saved profile links? Its decks will stay in Deck Builder.</p>
    <div id="listError" class="warn"></div><div class="actions end">${button("close","Cancel","xmark")}${button("confirmDelete","Delete list","trash","warn")}</div></div>`),
  confirmDelete:()=>saveList("delete",{},"List deleted. Decks kept."),
  library:()=>go("library"),builder:()=>location.href=builderURL(deck.id),
  print:()=>startPrint(false),one:()=>startPrint(true),reload:start,
  close:()=>bulkInProgress?$("#stop").click():modal.close(),prev:()=>navigate(-1),next:()=>navigate(1),
  import:()=>importDeck(),bulk:()=>importDeck(true),paste:pasteDeck,source,edit:editCard,notes:()=>editNotes(deck),
  draw:()=>draw(true),again:()=>draw(),pick:()=>{deck=decks.find(d=>d.id===drawn.id);go("library");$(".row.current")?.scrollIntoView({block:"nearest"});},
  expand:()=>dialog("Report Card",`<div class="stage">${card(deck)}</div>${cardActions()}`,"focus"),
  clear:()=>{chosen.clear();libraryRows();},
  reset:()=>{filters=emptyFilters();library();},
  refresh:async()=>{
    modal.close();
    try {
      await api(deck.id,{refresh:true,force:true});
      await load();
      libraryRows();
    } catch(err) { toast(err.message); }
  },
  pgprev:()=>{printSettings.page--;printPreview();},
  pgnext:()=>{printSettings.page++;printPreview();},send,printOptions:()=>send(true)
};
function pasteDeck() {
  const target=$("#destination")?.value || listID;
  const newName=$("#newList")?.value || "";
  dialog("Import a decklist",`<form id="paste" class="fields">
    ${destination()}
    ${field("Deck name","newName","",128)}
    ${field("Commander","newLeader","",150,false)}
    <label>Decklist<textarea required rows="8" id="text" maxlength="24000" placeholder="Commander&#10;1 Muldrotha, the Gravetide&#10;&#10;Deck&#10;1 Sol Ring&#10;1 Command Tower"></textarea></label>
    <label class="file-button">${icon("folder-open")} Open .txt<input type="file" id="textFile" accept=".txt,.dec,text/plain"></label>
    <p class="hint">A matching pasted deck name updates the existing entry. Identify the commander above or in a Commander section. Complete decks are scored automatically.</p>
    <div role="alert" class="warn"></div>
    <div class="actions end">${button("import","Back","arrow-left")}<button type="submit" class="primary">Import & open in Builder</button></div>
  </form>`);
  watchDestination();
  $("#destination").value=target;
  $("#destination").onchange();
  $("#newList").value=newName;
  $("#textFile").onchange=async event=>{
    const file=event.target.files[0];
    if (file) $("#text").value=await file.text();
  };
  const form=$("#paste");
  form.onsubmit=async event=>{
    event.preventDefault();
    const submit=form.querySelector("[type=submit]");
    submit.disabled=true;
    try {
      const lid=await destinationID();
      const r=await api("paste",{name:$("#newName").value,commander:$("#newLeader").value,text:$("#text").value,list:lid,provider:destinationProvider(lid)});
      provider=r.deck?.provider || provider;
      rememberList(lid);
      if (form.isConnected && modal.open) location.href=builderURL(r.id);
      else {await load();libraryRows();}
    } catch(err) {form.querySelector(".warn").textContent=err.message;submit.disabled=false;}
  };
}
root.addEventListener("click",ev=>{
  const b=ev.target.closest("button");
  if (!b) return;
  if (b.dataset.provider) { changeProvider(b.dataset.provider);return; }
  if (b.dataset.notes) { editNotes(decks.find(d=>d.id===b.dataset.notes));return; }
  if (b.dataset.sync) { syncDeck(b.dataset.sync);return; }
  const {action,deck:id,sort,layout}=b.dataset;
  if (action && actions[action]) actions[action]();
  if (id) {
    deck=decks.find(d=>d.id===id); libraryRows();
    if (matchMedia("(max-width: 960px)").matches) actions.expand();
  }
  if (sort) {
    filters.desc=filters.sort===sort?!filters.desc:sort==="power";
    filters.sort=sort; libraryRows();
  }
  if (layout) { printSettings.layout=layout;printSettings.page=0; printStudio(); }
});
app.addEventListener("input",ev=>{
  if (ev.target.id==="query") { filters.query=ev.target.value;libraryRows(); }
});
app.addEventListener("change",ev=>{
  const el=ev.target, id=el.id;
  if (mode==="library") {
    if (id==="list") {
      el.disabled=true;
      switchList(el.value).catch(err=>{el.disabled=false;el.value=listID;toast(err.message);});
      return;
    }
    if (["type","color","bracket"].includes(id)) filters[id]=el.value;
    if (el.dataset.pick) el.checked ? chosen.add(el.dataset.pick) : chosen.delete(el.dataset.pick);
    if (id==="all") visible().forEach(d=>el.checked?chosen.add(d.id):chosen.delete(d.id));
    libraryRows();
  }

  if (mode==="print") {
    printSettings[id]=el.type==="checkbox"?el.checked:el.value;
    printSettings.page=0;printPreview();
  }
});
start();
})();
