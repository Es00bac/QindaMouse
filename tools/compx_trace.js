#!/usr/bin/env node
/* Run allowlisted ATK HUB 3.2.28 source report classes in an isolated JS VM.
 *
 * No vendor executable, module initializer, imports, USB API or updater code
 * runs. Only the listed configuration classes are evaluated, verbatim. The
 * original source remains outside git; fixtures contain inputs and HID bytes.
 *
 * node tools/compx_trace.js /path/to/static/filter-B6RHekbD.js > vectors.json
 */
"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const crypto = require("node:crypto");

const input = process.argv[2];
if (!input) throw Error("expected ATK HUB static/filter-B6RHekbD.js path");
const source = fs.readFileSync(input, "utf8");
const digest = crypto.createHash("sha256").update(source).digest("hex");
if (digest !== "e62a7f70c49ed277fa7b4f850edd4c86cb88c824b48f6e79da997ff4c75fa3e6")
  throw Error("the source is not the reviewed ATK HUB 3.2.28 file");
const classes = ["Ke", "Le", "Dt", "Tt", "Ge", "Ne", "Xe", "Ze", "ct", "ht", "at", "st", "tt",
                 "We", "Ae", "rt", "ot", "Je", "et"];
const locations = {};
const context = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
function run(text) {
  return new vm.Script(text).runInContext(context, {timeout: 1000});
}
function constant(name) {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = source.match(new RegExp("e\\[e\\." + escaped + "=(\\d+)\\]"));
  if (!m) throw Error("missing vendor constant " + name);
  return Number(m[1]);
}
const commands = ["GetEEPROM", "SetEEPROM", "SetCurrentConfig", "SetWirelessDonglePair",
                  "GetWirelessDonglePairResult", "SetFarDistanceMode", "GetFarDistanceMode",
                  "SetDongleLightMode", "GetDongleLightMode", "Set4KRGBMode", "Get4KRGBMode", "RestoreFactory"];
const addresses = ["silentHeight", "angle", "rollingDelay", "stabilizationTime", "sensorEnable",
                   "dpiRGBLightingEffects", ...Array.from({length:16}, (_, i) => "macro" + i)];
run(`var Me=${JSON.stringify(Object.fromEntries(commands.map(n => [n, constant(n)])))};
     var we={Address:${JSON.stringify(Object.fromEntries(addresses.map(n => [n, constant(n)])))}};
     var B={Off:"off",SteadyOn:"steady",Breathing:"breathing",ConnectReportRate:"rate",
            BatteryLight:"battery",LowBatteryLight:"low-battery"};
     var S={Slow:"slow",Medium:"medium",Fast:"fast"};
     var se={Low:"low",Medium:"medium",High:"high"};
     var Be={sum:values=>values.reduce((sum,n)=>sum+n,0)};
     var i=(object,key,value)=>Object.defineProperty(object,key,
               {value,writable:true,configurable:true,enumerable:true});`);
for (const name of classes) {
  const start = source.indexOf(name + "=class");
  if (start < 0) throw Error("missing report class " + name);
  let expression;
  for (let end = source.indexOf("}", start); end >= 0; end = source.indexOf("}", end + 1)) {
    const candidate = source.slice(start, end + 1);
    try { new vm.Script("var " + candidate); expression = candidate; break; }
    catch (error) { if (!(error instanceof SyntaxError)) throw error; }
  }
  if (!expression) throw Error("incomplete report class " + name);
  locations[name] = {start, end: start + expression.length,
    sha256: crypto.createHash("sha256").update(expression).digest("hex")};
  run("var " + expression);
  if (name === "Ke") {
    for (const property of ["SIZE", "baseOffset"]) {
      const m = source.slice(start + expression.length).match(new RegExp('^,i\\(Ke,"' + property + '",(\\d+)\\)'))
        || source.slice(start + expression.length, start + expression.length + 100)
          .match(new RegExp('i\\(Ke,"' + property + '",(\\d+)\\)'));
      if (!m) throw Error("missing Ke." + property);
      run("Ke." + property + "=" + Number(m[1]));
    }
  }
}
const definitions = [
  ["profile-2", "Le", "create", 1],
  ["pair-2-11", "Dt", "get", {cidMid:{cid:2,mid:11}}],
  ["pair-status", "Tt", "get"],
  ["long-range-on", "Ge", "create", {farDistance:1}],
  ["receiver-battery", "Xe", "create", {mode:"battery"}],
  ["receiver-rgb", "Ne", "create", {mode:2,color:[18,52,86],brightness:"high",speed:"fast",sleep:1}],
  ["lod-2", "Ze", "create", {silentHeight:2}],
  ["angle-minus-15", "ct", "create", {sensorAngle:-15,sensorAngleEnable:1}],
  ["wheel-delay-7", "ht", "create", {rollingDelay:7}],
  ["sensor-settings", "at", "create", {keyDebounceTime:4,moveSync:1,sleepTime:120,lineCorrection:0,rippleCorrection:1}],
  ["sensor-performance", "st", "create", {sensorSleepEnabled:1,sensorSleepTime:120,sensorModel:2}],
  ["dpi-light", "tt", "create", {mode:"breathing",brightness:"high",speed:"fast"}],
];
const traces = definitions.map(([id, builder, method, inputs]) => {
  const expression = `${builder}.${method}(${inputs === undefined ? "" : JSON.stringify(inputs)})`;
  const payload = Array.from(run(expression + ".toUint8Array()"));
  return {id, builder, method, inputs: inputs ?? null,
          reports: [Buffer.from([8, ...payload]).toString("hex")]};
});
for (const [id, address, values] of [
  ["back-dpi-up",108,[2,2,0]], ["right-disable",100,[1,0,0]],
  ["middle-wheel-up",104,[11,1,0]], ["forward-tilt-right",112,[3,2,0]],
  ["dpi-profile-2",116,[9,162,0]], ["left-fire",96,[4,40,3]],
  ["back-macro-hold",108,[6,2,254]],
]) {
  const payload = Array.from(run(`rt.createOne(${address},new Ae(Ae.createDataView(...${JSON.stringify(values)}),0)).toUint8Array()`));
  traces.push({id,builder:"Ae/rt",method:"createOne",inputs:{address,values},
    reports:[Buffer.from([8,...payload]).toString("hex")]});
}
function method(name) {
  const start = source.indexOf("async " + name + "(", source.indexOf("Wt=class"));
  if (start < 0) throw Error("missing controller method " + name);
  for (let end = source.indexOf("}", start); end >= 0; end = source.indexOf("}", end + 1)) {
    const text = source.slice(start,end+1);
    try {
      new vm.Script("(class{" + text + "})");
      locations[name] = {start,end:end+1,sha256:crypto.createHash("sha256").update(text).digest("hex")};
      return text;
    } catch (error) { if (!(error instanceof SyntaxError)) throw error; }
  }
  throw Error("incomplete method " + name);
}
(async () => {
  run(`var captured=[]; var controller=new (class {${method("resetDevice")} ${method("_resetMacro")}
    async transferForResult(report){captured.push([8,...report.toUint8Array()]);return {data:report.raw};}
    result(){return true;}})();`);
  await run("controller.resetDevice()");
  traces.push({id:"factory-reset",builder:"Wt.resetDevice/_resetMacro",method:"resetDevice",inputs:null,
    reports:Array.from(run("captured"), bytes=>Buffer.from(bytes).toString("hex"))});
  process.stdout.write(JSON.stringify({provenance: {engine:"node:vm-source-classes", source:"atk-hub 3.2.28 static/filter-B6RHekbD.js",
    sha256:digest, classes:locations,
    stubs:["defineProperty", "lodash sum", "symbolic UI enum keys; wire values are from the vendor classes",
           "transferForResult captures the vendor report object; result only returns true"]}, traces}, null, 1) + "\n");
})().catch(error=>{process.stderr.write(error.stack + "\n");process.exitCode=1;});
