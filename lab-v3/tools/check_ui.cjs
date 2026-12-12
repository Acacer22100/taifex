const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const root=require('node:path').resolve(__dirname,'..');
const data=JSON.parse(fs.readFileSync(process.argv[2]||root+'/data/public.json','utf8'));
const nodes=new Map();
function node(s){if(s==='#vix-file')return null;if(!nodes.has(s))nodes.set(s,{innerHTML:'',textContent:'',value:'',classList:{toggle(){},remove(){}}});return nodes.get(s);}
const context=vm.createContext({window:{MEL_DATA:data,addEventListener(){},scrollTo(){}},document:{querySelector:node,querySelectorAll:()=>[],body:{classList:{remove(){},toggle(){}}}},location:{hash:'#publicdata',protocol:'file:'},console,Intl,Date,Number,String,Math,Set,Map});
vm.runInContext(fs.readFileSync(root+'/engineering.js','utf8'),context);
vm.runInContext(fs.readFileSync(root+'/app.js','utf8'),context);
for(const text of ['完整對帳','月末缺價','首次觸價','假設 Q 尾端','歷史日曆','完整市場 Q、P 與可成交期望值仍未啟用'])assert.ok(node('#main').innerHTML.includes(text),text);
assert.ok(!node('#main').innerHTML.includes('undefined'));
// A passing test job alone did not catch missing concurrently published inputs.
// This release check ties the actual public payload to all reviewed inputs.
const reviewed=JSON.parse(fs.readFileSync(root+'/config/reviewed-history.json','utf8')).sources;
assert.equal(data.institution_audit.reviewed_history_errors?.length,0,'published reviewed-history artifacts must have no errors');
assert.deepEqual(data.institution_audit.reviewed_history_sources.map(x=>x.id).sort(),reviewed.map(x=>x.id).sort(),'published payload must contain every registered reviewed source');
for(const entry of reviewed)assert.ok(node('#main').innerHTML.includes(entry.id),'rendered historical source '+entry.id);
assert.equal(data.institution_audit.settlement_reform_2008?.settlement_dates_matched,6,'actual six boundary dates required');
assert.equal(data.institution_audit.settlement_reform_2008?.native_last_trade_dates_matched,4,'actual four TX/MTX native last trade dates required');
assert.ok(data.institution_audit.planned_calendar_audit.some(x=>x.date==='2016-09-28'&&x.status==='planned_open_later_suspended'));
for(const text of ['計畫開市與後續實際停市','2008 年結算改制邊界','未重算'])assert.ok(node('#main').innerHTML.includes(text));
assert.equal(data.institution_audit.historical_cost_boundary?.observed_trade_rows,4,'actual four observed boundary trades required');
assert.equal(data.institution_audit.historical_cost_boundary?.fee_components_supported,12);
assert.equal(data.institution_audit.historical_cost_boundary?.full_historical_costs_certified,false);
for(const text of ['2013 費用與期交稅版本','equity_tax_2013','equity_tax_2016','equity_tax_2019','尚缺核准原函'])assert.ok(node('#main').innerHTML.includes(text));
assert.equal(data.institution_audit.index_sampling_history?.contract_dates_matched,12,'twelve actual contract-date boundaries required');
assert.equal(data.institution_audit.index_sampling_history?.native_last_days_matched,8);
assert.equal(data.institution_audit.index_sampling_history?.price_recalculation_certified,false);
assert.equal(data.institution_audit.index_sampling_history?.later_revision_lead?.attachment_verified,false);
for(const text of ['2012／2014 指數取樣版本','未倒填5秒','201402W4','2019 法令修訂線索'])assert.ok(node('#main').innerHTML.includes(text));
assert.ok(node('#main').innerHTML.includes('unpriced-series-diagnosis.json'));
context.location.hash='#options';vm.runInContext('render()',context);
const valid=data.options.chain.find(r=>r.observed_rate_scenario?.status==='research_scenario');assert.ok(valid,'actual observed-rate priced row required');
node('#chain-contract').value=valid.contract;node('#chain-session').value=valid.session;node('#chain-kind').value='all';node('#chain-rate').value='observed';
vm.runInContext('drawChain()',context);
assert.ok(node('#chain-table').innerHTML.includes('research_scenario')||node('#chain-table').innerHTML.includes('unavailable'));
assert.ok(!node('#chain-table').innerHTML.includes('undefined'));
node('#chain-rate').value='zero';vm.runInContext('drawChain()',context);assert.ok(node('#chain-table').innerHTML.includes('零利率'));
console.log(JSON.stringify({engineering_page:'passed',observed_rate_selector:'passed',zero_rate_selector:'passed',quote_rows:data.options.rows,full_audit_rows:data.intraday_full_audit.series_checked}));

context.location.hash='#factors';vm.runInContext('render()',context);assert.ok(node('#main').innerHTML.includes('tx_adjacent_minute_rv_single_book'));console.log('native RV factor render passed; browser visual is still unverified');
