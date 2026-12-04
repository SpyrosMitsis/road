// Dash's active-view store drives the shared analytical panel.
(() => {
    const getTab = event => event.target.closest("#view-tabs [role=tab]");

    document.addEventListener("click", event => {
        const tab = getTab(event);
        if (!tab || tab.getAttribute("aria-selected") === "true") return;
        const previous = tab.parentElement.querySelector('[aria-selected="true"]');
        previous.tabIndex = -1;
        previous.setAttribute("aria-selected", "false");
        tab.tabIndex = 0;
        tab.setAttribute("aria-selected", "true");
        document.getElementById("view").setAttribute("aria-labelledby", tab.id);
        window.dash_clientside.set_props("active-view", {data: tab.dataset.view});
    });

    document.addEventListener("keydown", event => {
        const tab = getTab(event);
        if (!tab || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        const tabs = [...tab.parentElement.children];
        const last = tabs.length - 1;
        const index = tabs.indexOf(tab);
        const offsets = {ArrowLeft: -1, ArrowRight: 1};
        const next = event.key === "Home" ? 0 : event.key === "End" ? last
            : (index + offsets[event.key] + tabs.length) % tabs.length;
        event.preventDefault();
        tabs[next].focus();
        tabs[next].click();
    });
})();
