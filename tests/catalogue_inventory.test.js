// Run with node --test tests/catalogue_inventory.test.js
const {test, beforeEach} = require('node:test');
const assert = require('node:assert/strict');

global.window = global;
global.document = {getElementById: () => ({dataset:{url:'/card-catalogue'}})};
require('../static/js/catalogue_inventory.js');
const inv = window.CatalogueInventory;

beforeEach(async () => {
  inv.lots.clear();
  inv.byID.clear();
  global.fetch = async url => ({ok:true, json:async () => ({
    ok:true, revision:1, decks:{7:'Test'}, artwork:{proxy:'yes_remove_bleed'},
    binders:[{name:'Deck box',includeInUpgrades:true},{name:'Display',includeInUpgrades:false}],
    cards:[
      ['a','a','Sol Ring','AAA','1','uncommon','Artifact','{1}',1,'[]','Alpha',null,'',false],
      ['b','b','Test card','BBB','2','rare','Creature','{W}{G}',2,'["W","G"]','Beta',null,'',true]
    ],
    rows:[
      ['owned','a',4,0,0,0,['Ramp'],4,{}],
      ['proxy','b',2,1,0,-1,['Removal'],3,{}],
      ['display','a',8,0,1,1,['Ramp','Removal'],2,{}],
      ['wanted','b',5,2,0,-1,['Draw'],1,{}]
    ]
  })});
  await inv.load();
});

const results=(filters={},scope='all')=>inv.results({
  scope, filters:{tags:[],...filters},q:'',sort:'recent'
}).map(row=>row.id);

test('All unassigned physical copies qualify automatically unless excluded by binder',()=>{
  const card=inv.lots.get('owned');
  assert.equal(inv.available(card),4);
  assert.equal(inv.summary().counts.upgrades,6);
  card.assign[7]=1;
  assert.equal(inv.available(card),3);
  assert.equal(inv.summary().counts.upgrades,5);
  card.assign[7]=4;
  assert.deepEqual(results({},'upgrades'),['proxy']);
  delete card.assign[7];
  assert.equal(inv.available(card),4);
  card.binder=1;
  assert.equal(inv.available(card),0);
  assert.equal(inv.free(card),4);
  card.binder=-1;
  assert.equal(inv.available(card),4);
});

test('Tag filters include either tag and do not duplicate entries matching both',()=>{
  const tags=['Ramp','Removal'];
  assert.deepEqual(results({tags}),['owned','proxy','display']);
  assert.deepEqual(results({tags,status:'Owned'}),['owned','display']);
  assert.deepEqual(results({tags,excluded:['Removal']}),['owned']);
  assert.deepEqual(results({tags},'upgrades'),['owned','proxy']);
  assert.deepEqual(results({}),['owned','proxy','display','wanted']);
});

test('Current Set filters combine with finish, status and availability',async ()=>{
  assert.deepEqual(results({rarity:['rare','common'],color:['W','multi_has_selected']}),['proxy','wanted']);
  assert.deepEqual(results({color:['colorless'],digital:'exclude',finish:'Foil'}),['display']);
  assert.deepEqual(results({operator:'<=',mana:'1',set:'aaa, bbb',type:'Artifact'}),['owned','display']);
  assert.deepEqual(results({duplicates:'yes',status:'Proxy'}),['proxy']);
  await inv.loadArtwork();
  assert.deepEqual(results({alternate:'yes_remove_bleed'}),['proxy']);
  assert.deepEqual(results({alternate:'no'}),['owned','display','wanted']);
});
