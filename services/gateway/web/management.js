"use strict";

let desk = "orders";
let inventory = [], categories = [];
let report = [], period = 7, archived = false;
const products = $("#products"), dashboard = $("#dashboard");
async function switchDesk(next) {
  desk = next;
  for (const tab of document.querySelectorAll("[data-desk]"))
    tab.ariaPressed = String(tab.dataset.desk === next);
  $(".tracking-layout").hidden = next !== "orders";
  dashboard.hidden = next !== "dashboard";
  products.hidden = next !== "products";
  if (next === "orders") return;
  const target = next === "dashboard" ? dashboard : products;
  target.innerHTML = '<p class="loading-panel" role="status">Loading…</p>';
  try {
    if (next === "dashboard") {
      report = (await api("/api/admin/dashboard")).days;
      drawReport();
    } else {
      ({items:inventory,categories}=await api("/api/admin/catalog"));
      renderInventory();
    }
    animateChange(target,[{opacity:.4,transform:"translateY(8px)"},{opacity:1,transform:"none"}],220);
  } catch(error) {
    target.innerHTML=`<div class="error-panel">${esc(error.message)} <button class="text-action" data-desk="${next}">Try again</button></div>`;
  }
}
$("#manage-link").onclick=async()=>{
  accountMenu.open=false;
  await setView("tracking");
  switchDesk("products");
};
function drawReport() {
  const days=report.slice(-period);
  const sum=field=>days.reduce((n,d)=>n+d[field],0);
  const peak=Math.max(1,...days.map(d=>d.orders));
  const totals=new Map();
  for (const d of days) for (const [name,n] of Object.entries(d.dishes)) totals.set(name,(totals.get(name)||0)+n);
  const best=[...totals].sort((a,b)=>b[1]-a[1]).slice(0,5);
  const columns=days.map((day,i)=>{
    const date=shortDate.format(new Date(day.date+"T12:00:00"));
    const label=period<=7 || !(i%6) || i===period-1;
    return `<button class="chart-column" data-day="${i}" aria-label="${date}: ${day.orders} ${day.orders===1?"order":"orders"}, ${money(day.total)}">
      <svg viewBox="0 0 40 150" preserveAspectRatio="none" aria-hidden="true">
        <rect x="5" y="${150-day.orders*146/peak}" width="30" height="${day.orders*146/peak}" rx="3"/>
      </svg><span>${label?date:""}</span></button>`;
  }).join("");
  dashboard.innerHTML=`<div class="desk-heading"><h2>Order overview</h2>
    <select id="period" aria-label="Order period">${[1,7,30].map(n=>`<option value="${n}" ${period===n?"selected":""}>${n===1?"Today":"Last "+n+" days"}</option>`).join("")}</select></div>
    <div class="report panel">
    <dl class="stats">${[["Confirmed orders",sum("orders")],["Order value",money(sum("total"))],["Pending",sum("pending")],["Cancelled",sum("cancelled")]].map(([label,value])=>`<div><dt>${label}</dt><dd>${value}</dd></div>`).join("")}</dl>
    <div class="report-body"><div><h3>Orders by day</h3><p id="day-label" class="muted" aria-live="polite"></p>
    <div class="order-plot">${columns}</div></div>
    <div class="top-dishes"><h3>Top dishes</h3>
    ${best.length ? best.map(([name,n],i)=>`<div><small>0${i+1}</small><span>${esc(name)}</span><b>${n}</b></div>`).join("") : '<p class="muted">No confirmed orders in this period.</p>'}</div></div>
    <p class="muted small">Confirmed order value includes delivery fees. Dates use Istanbul time.</p></div>`;
  $("#period").onchange = e=>{ period=Number(e.target.value);drawReport(); };
  const highlight=column=>{
    for (const el of dashboard.querySelectorAll("[data-day]")) el.classList.toggle("picked",el===column);
    $("#day-label").textContent=column.getAttribute("aria-label");
  };
  for (const el of dashboard.querySelectorAll("[data-day]")) el.onfocus=el.onpointerenter=el.onclick=()=>highlight(el);
  highlight(dashboard.querySelector("[data-day]:last-child"));
}
function renderInventory() {
  const rows=inventory.filter(m=>!!m.archived===archived);
  products.innerHTML=`<div class="desk-heading"><h2>Menu & stock</h2>
    <button class="button primary" id="new-product">+ Add product</button></div>
    <div class="stock-filters"><span>${rows.length} ${rows.length===1?"product":"products"}</span>
    <button id="toggle-archive" class="text-action">${archived?"Show current menu":"Archived products"}</button></div>
    <div class="panel inventory">${rows.map(m=>`<article class="stock-row">
      <img src="${esc(m.photo)}" alt="" width="76" height="64" loading="lazy">
      <div><h3>${esc(m.name)}</h3><small>${esc(categoryLabels[m.category])}</small></div>
      <strong>${money(m.price)}</strong>
      <span class="stock-state ${!m.available?"low":""}">${archived?"Archived":!m.available?"Sold out":m.stock===null?"Unlimited":m.stock+" left"}</span>
      <div>${archived?"":`<button class="text-action" data-product="${m.id}">Edit</button>`}
      <button class="text-action" data-archive="${m.id}">${archived?"Restore":"Remove"}</button></div>
    </article>`).join("") || "<p>No products here.</p>"}</div>`;
  $("#toggle-archive").onclick=()=>{archived=!archived;renderInventory();};
  $("#new-product").onclick=()=>editProduct();
}

async function saveProduct(data,button) {
  button.disabled=true;
  try {
    await api("/api/admin/catalog","POST",data);
    modal.close();
    if (!data.id) archived=false;
    await switchDesk("products");
    toast("Menu updated.");
  } catch(error) { showProblem(error); } finally {button.disabled=false;}
}
let previewURL;
modal.addEventListener("close",()=>{if (previewURL) URL.revokeObjectURL(previewURL);});
function editProduct(item) {
  showPanel(`<form class="account-body" id="product-form">
    <h2 id="store-title">${item?"Edit product":"Add product"}</h2>
    <div class="photo-editor">
      <img id="product-preview" ${item?`src="${esc(item.photo)}"`:"hidden"} alt="" width="86" height="80">
      <div><label for="product-photo">Product photo</label><input id="product-photo" type="file" accept="image/jpeg,image/png,image/webp" ${item?"":"required"}></div>
    </div>
    <label for="product-name">Product name</label><input id="product-name" required minlength="2" maxlength="64" value="${esc(item?.name)}">
    <label for="product-description">Description</label><textarea id="product-description" rows="2" required minlength="2" maxlength="160">${esc(item?.description)}</textarea>
    <label for="product-category">Category & extras</label><select id="product-category">${categories.map(c=>`<option value="${c}" ${item?.category===c?"selected":""}>${categoryLabels[c]}</option>`).join("")}</select>
    <div class="product-numbers"><label>Price (₺)<input id="product-price" type="number" required min="0.01" max="100000" step="0.01" value="${item?item.price/100:""}"></label>
    <label>Stock<input id="product-stock" type="number" min="0" max="99999" step="1" placeholder="Unlimited" value="${item?.stock??""}"></label></div>
    <label class="option-line"><input type="checkbox" id="product-available" ${!item||item.enabled?"checked":""}>Available to order</label>
    <button class="button primary checkout">Save product</button></form>`);
  $("#product-photo").onchange=e=>{
    const file=e.target.files[0];
    if (!file) return;
    if (previewURL) URL.revokeObjectURL(previewURL);
    $("#product-preview").src=previewURL=URL.createObjectURL(file);
    $("#product-preview").hidden=false;
  };
  $("#product-form").onsubmit=async e=>{
    e.preventDefault();
    const submit=e.target.querySelector("button");
    submit.disabled=true;
    try {
      const file=$("#product-photo").files[0];
      await saveProduct({id:item?.id,category:$("#product-category").value,
        name:$("#product-name").value,description:$("#product-description").value,available:$("#product-available").checked,
        price:Math.round(Number($("#product-price").value)*100),previous_stock:item?.stock,
        stock:$("#product-stock").value===""?null:Number($("#product-stock").value),
        image:file?await uploadPhoto(file):undefined},submit);
    } catch(error) {showProblem(error); submit.disabled=false;}
  };
}
document.addEventListener("click",e=>{
  const button=e.target.closest("button");
  if (!button) return;
  const d=button.dataset;
  if (d.desk) switchDesk(d.desk);
  if (d.product) editProduct(inventory.find(m=>m.id===d.product));
  if (d.archive) {
    const m=inventory.find(x=>x.id===d.archive);
    showPanel(`<div class="account-body"><h2 id="store-title">${m.archived?"Restore product?":"Remove product?"}</h2>
      <p>${esc(m.name)} ${m.archived?"will return to the menu.":"will leave the menu. Past orders will keep their details."}</p>
      <button id="confirm-product" class="button primary checkout">${m.archived?"Restore":"Remove"}</button></div>`);
    $("#confirm-product").onclick=e=>saveProduct({id:m.id,action:m.archived?"restore":"archive"},e.currentTarget);
  }
});
