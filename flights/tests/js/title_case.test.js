const test=require('node:test');
const assert=require('node:assert/strict');
const {titleCase}=require('../../../static/js/title_case.js');
const rules=require('../../../static/js/title_case_rules.json');
test('book-style UI titles keep minor words lowercase except at title boundaries',()=>{
 assert.equal(titleCase('review of deficiencies identified on airman knowledge test',rules),'Review of Deficiencies Identified on Airman Knowledge Test');
 assert.equal(titleCase('to and from',rules),'To and From');
 assert.equal(titleCase('completion of a flight review',rules),'Completion of a Flight Review');
 assert.equal(titleCase('save and continue',rules),'Save and Continue');
});
test('aviation acronyms, identifiers, mixed-case brands and numeric hints are preserved',()=>{
 assert.equal(titleCase('FAA IPC in a B737 with RNAV and WINGS',rules),'FAA IPC in a B737 with RNAV and WINGS');
 assert.equal(titleCase('iOS TestFlight and Direct2Logbook',rules),'iOS TestFlight and Direct2Logbook');
 assert.equal(titleCase('##.#',rules),'##.#');
 assert.equal(titleCase('6mo / 12mo / 24mo',rules),'6mo / 12mo / 24mo');
});

test('airport codes and routes remain uppercase in UI headings and links',()=>{
 for(const value of ['IAH','MEM','KIAH','CYUL','IAH-MEM','KIAH-KMEM'])assert.equal(titleCase(value,rules),value);
 assert.equal(titleCase('IAH / ICAO KIAH / IATA IAH',rules),'IAH / ICAO KIAH / IATA IAH');
});
