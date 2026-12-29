$("#foot").textContent = DATA.footer || "";
build(); select(state.sel); renderTab();
if (document.fonts && document.fonts.ready) document.fonts.ready.then(function(){ build(); select(state.sel); });
