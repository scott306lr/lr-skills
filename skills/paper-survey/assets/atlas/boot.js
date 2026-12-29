$("#foot").textContent = DATA.footer || "";
showView(state.view); applyFilters(); select(state.sel); renderTab();
if (document.fonts && document.fonts.ready) document.fonts.ready.then(redraw);
