const test=require('node:test');
const assert=require('node:assert/strict');
const {hasMore}=require('../../../static/js/endorsement_overflow.js');
test('endorsement overflow indicator follows remaining content and ignores rounding at the bottom',()=>{
 assert.equal(hasMore({scrollHeight:1200,clientHeight:600,scrollTop:0}),true);
 assert.equal(hasMore({scrollHeight:1200,clientHeight:600,scrollTop:300}),true);
 assert.equal(hasMore({scrollHeight:1200,clientHeight:600,scrollTop:598}),false);
 assert.equal(hasMore({scrollHeight:500,clientHeight:600,scrollTop:0}),false);
});
