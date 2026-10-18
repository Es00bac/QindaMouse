/* Offline original-code framing reference. No vendor app or device is opened.
 * node tools/razer_webhid_reference.cjs shared-index.json output-directory
 * The input is produced by analyze_razer_webhid.cjs from the exact 153 bundle.
 */
'use strict';
const fs=require('fs'),path=require('path'),vm=require('vm'),crypto=require('crypto');
const [indexFile,output]=process.argv.slice(2);
if (!indexFile||!output) throw Error('expected static bundle index and fixture directory');
const index=JSON.parse(fs.readFileSync(indexFile,'utf8'));
const methods=index.modules['7755'].classes.dc;
const names=['_createDataSend','_getTransactionId','_calculateChecksum'];
const sandbox=vm.createContext({});
new vm.Script(`class OriginalFramer {${names.map(n=>methods[n].source).join('\n')}}; globalThis.framer=new OriginalFramer();`).runInContext(sandbox,{timeout:1000});
const cases=[
 ['polling-125',0x0005,[8]],
 ['dpi-two-stages',0x0406,[1,2,2,1,3,32,3,132,0,0,2,6,64,6,164,0,0]],
 ['current-xy',0x0405,[0,6,64,6,164,0,0]],
 ['normal-key',0x020c,[1,15,0,2,2,3,4,0,0,0]],
 ['hypershift-key',0x020c,[1,15,1,2,2,3,4,0,0,0]],
 ['wheel-free',0x0214,[1,1]],
 ['acceleration-on',0x0216,[1,1]],
 ['smart-reel-on',0x0217,[1,1,...Array(78).fill(0)]],
];
fs.mkdirSync(output,{recursive:true});
for (const [name,command,payload] of cases) {
 sandbox.header=[payload.length,command>>8,command&255];sandbox.payload=payload;
 const body=new vm.Script('framer.transactionId=1; Array.from(framer._createDataSend(header,payload));').runInContext(sandbox,{timeout:1000});
 const fixture={oracle:{kind:'vendor-js-framer',source_url:'https://apps.razer.com/synapse/products/153/mw/763.83530798387dd9e41ad7.js',
   source_sha256:index.sha256,execution:'Only the three original pure framing methods execute in a Node VM. Payloads are explicit source-derived test inputs. No device, installer, network or bundle bootstrap.',
   methods:names.map(n=>({name:n,start:methods[n].start,end:methods[n].end,sha256:crypto.createHash('sha256').update(methods[n].source).digest('hex')}))},
   command,payload:Buffer.from(payload).toString('hex'),report:Buffer.from([0,...body]).toString('hex')};
 fs.writeFileSync(path.join(output,name+'.json'),JSON.stringify(fixture,null,2)+'\n');
}
console.log(`Wrote ${cases.length} complete original-framer fixtures`);
