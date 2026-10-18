#!/usr/bin/env node
/* Static source index for an archived Razer webpack bundle; never evaluates it.
 * Uses the Babel parser supplied by the Portage-owned REA package on qinda.
 * Usage: node tools/analyze_razer_webhid.cjs bundle.js index.json
 */
'use strict';
const fs = require('fs');
const crypto = require('crypto');
const {parse} = require(process.env.QINDAMOUSE_BABEL_PARSER || '/usr/lib/rea-agents/node_modules/@babel/parser');
const [input, output] = process.argv.slice(2);
if (!input || !output) throw new Error('expected input bundle and output index');
const source = fs.readFileSync(input, 'utf8');
const tree = parse(source, {sourceType: 'unambiguous'});
function* walk(node, lexicalScope = false) {
    const stack = [node];
    while (stack.length) {
        const current = stack.pop();
        if (!current || typeof current !== 'object') continue;
        if (current.type) yield current;
        if (lexicalScope && current !== node && /^(?:Function|ArrowFunction|Class)/.test(current.type)) continue;
        for (const [key, value] of Object.entries(current)) {
            if (['loc', 'start', 'end', 'extra', 'comments'].includes(key)) continue;
            if (Array.isArray(value)) stack.push(...value);
            else if (value && typeof value === 'object') stack.push(value);
        }
    }
}
const name = node => node?.name ?? node?.value;
const code = node => ({start: node.start, end: node.end, source: source.slice(node.start, node.end)});
function staticValue(node) {
    if (['NumericLiteral','StringLiteral','BooleanLiteral'].includes(node.type)) return node.value;
    if (node.type === 'UnaryExpression' && node.operator === '-') return -staticValue(node.argument);
    if (node.type === 'SequenceExpression') return staticValue(node.expressions.at(-1));
    if (node.type === 'ArrayExpression') return node.elements.map(staticValue);
    if (node.type === 'NewExpression' && name(node.callee) === 'Uint8Array' && node.arguments.length === 1 &&
        node.arguments[0].type === 'ArrayExpression') return staticValue(node.arguments[0]);
    throw new Error('not a static literal');
}
const modules = {};
for (const object of walk(tree)) {
    if (object.type !== 'ObjectExpression' || object.properties.length < 5 ||
        !object.properties.every(p => p.type === 'ObjectProperty' && p.key.type === 'NumericLiteral' &&
            ['FunctionExpression','ArrowFunctionExpression'].includes(p.value.type))) continue;
    for (const property of object.properties) {
        const fn = property.value;
        const id = name(property.key);
        const requireName = name(fn.params[2]);
        const record = {start: fn.start, end: fn.end, requires: {}, exports: {}, declarations: {}, classes: {}};
        for (const node of walk(fn.body, true)) {
            if (node.type === 'FunctionDeclaration' && node.id) record.declarations[node.id.name] = code(node);
            if (node.type === 'VariableDeclarator' && node.id.type === 'Identifier' && node.init) {
                record.declarations[node.id.name] = code(node.init);
                try { record.declarations[node.id.name].static_value = staticValue(node.init); } catch {}
                if (node.init.type === 'CallExpression' && name(node.init.callee) === requireName &&
                    node.init.arguments[0]?.type === 'NumericLiteral')
                    record.requires[node.id.name] = node.init.arguments[0].value;
            }
            if (node.type === 'CallExpression' && node.callee.type === 'MemberExpression' &&
                name(node.callee.object) === requireName && name(node.callee.property) === 'd') {
                const exports = node.arguments[1];
                if (exports?.type === 'ObjectExpression') for (const item of exports.properties) {
                    const returned = item.value?.body?.body?.find(n => n.type === 'ReturnStatement')?.argument;
                    if (returned) record.exports[name(item.key)] = code(returned);
                }
            }
            if (node.type === 'ClassDeclaration' || node.type === 'ClassExpression') {
                const methods = {};
                for (const method of node.body.body) if (method.key) methods[name(method.key)] = code(method);
                record.classes[name(node.id) || String(node.start)] = methods;
            }
        }
        modules[id] = record;
    }
}
fs.writeFileSync(output, JSON.stringify({file: input,
    sha256: crypto.createHash('sha256').update(source).digest('hex'),
    analysis: 'Babel AST index; no bundle code executed', modules}));
console.log(`${input}: ${Object.keys(modules).length} statically indexed modules`);
