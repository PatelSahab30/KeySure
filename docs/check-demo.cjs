// Runs the generated report script with a small DOM substitute. No network or user data.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[2] || __dirname + "/demo.html", "utf8");
const nodes = {};
for (const [, id] of html.matchAll(/ id="([^"]+)"/g)) {
  nodes[id] = {
    children: [], value: "", textContent: "", innerHTML: "", listeners: {},
    setAttribute(k,v){this[k]=v}, appendChild(b){this.children.push(b)},
    addEventListener(type,f){this.listeners[type]=f}, focus(){}
  };
}
nodes.prompt.textContent = "bright stars shine over the quiet lake";
let clock = 0;
const context = {document: {getElementById: id=>nodes[id], createElement: ()=>({setAttribute(){}})},
                 performance: {now:()=>clock}};
vm.runInNewContext(html.split("<script>")[1].split("</script>")[0], context);
assert.equal(nodes.tabs.children.length, 3);
assert.match(nodes.stats.innerHTML,/36 \/ 48 correct rankings/);
for (const b of nodes.tabs.children) {
  b.onclick();
  const start = nodes.stats.innerHTML;
  nodes.slider.oninput({target: {value: 10000}});
  assert.match(nodes.stats.innerHTML,/48 \/ 48 own scores rejected/);
  nodes.slider.oninput({target:{value:0}});
  assert.match(nodes.stats.innerHTML,/48 \/ 48 rivals passed/);
  nodes.reset.onclick();
  assert.equal(nodes.stats.innerHTML,start);
  assert.doesNotMatch(nodes.roc.innerHTML + nodes.hist.innerHTML,/NaN|Infinity/);
}
const input = nodes.practiceInput;
for(const ch of nodes.prompt.textContent){
  input.selectionStart=input.selectionEnd=input.value.length;
  const event={key:ch,code:ch,preventDefault(){}};
  input.listeners.keydown(event);
  input.value+=ch;
  input.listeners.input();
  clock+=75;
  input.listeners.keyup(event);
  clock+=40;
}
assert.match(nodes.practiceNote.textContent,/Complete.*75 ms.*40 ms/);
nodes.clear.onclick();
assert.equal(input.value,"");
input.listeners.paste({preventDefault(){}});
assert.match(nodes.practiceNote.textContent,/discarded/);
console.log("Dashboard checks passed: feature sets, slider limits, reset, typing and paste rejection.");
