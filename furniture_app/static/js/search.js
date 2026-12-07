/* FurniHub search: live suggestions + search-by-image panel */
(function () {
    "use strict";

    document.querySelectorAll(".fh-search").forEach(function (root) {
        var form = root.querySelector(".fh-search-bar");
        var input = root.querySelector(".fh-search-input");
        var list = root.querySelector(".fh-suggest");
        var camera = root.querySelector(".fh-camera");
        var panel = root.querySelector(".fh-image-panel");
        var imageForm = root.querySelector(".fh-image-form");
        var fileInput = imageForm.querySelector('input[type="file"]');
        var drop = root.querySelector(".fh-drop");
        var suggestUrl = root.dataset.suggestUrl;
        var action = root.dataset.action;
        var timer = null, active = -1, items = [], lastQuery = "";

        /* ---------- suggestions ---------- */
        function closeList() {
            list.hidden = true;
            list.innerHTML = "";
            active = -1;
            items = [];
        }

        function escapeHtml(s) {
            return s.replace(/[&<>"']/g, function (c) {
                return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
            });
        }

        function highlight(label, q) {
            var i = label.toLowerCase().indexOf(q.toLowerCase());
            if (i < 0) return escapeHtml(label);
            return escapeHtml(label.slice(0, i)) + "<b>" + escapeHtml(label.slice(i, i + q.length)) +
                "</b>" + escapeHtml(label.slice(i + q.length));
        }

        function go(item) {
            if (item.type === "category") {
                window.location = action + "?category=" + encodeURIComponent(item.category);
            } else {
                input.value = item.label;
                form.submit();
            }
        }

        function render(suggestions, q) {
            items = suggestions;
            if (!suggestions.length) { closeList(); return; }
            list.innerHTML = suggestions.map(function (s, i) {
                var icon = s.type === "category" ? "fa-th-large" : "fa-search";
                var tag = s.type === "category" ? '<span class="fh-suggest-tag">Category</span>' : "";
                return '<li role="option" data-i="' + i + '"><i class="fa ' + icon + '"></i><span>' +
                    highlight(s.label, q) + "</span>" + tag + "</li>";
            }).join("");
            list.hidden = false;
            active = -1;
        }

        function fetchSuggestions() {
            var q = input.value.trim();
            if (q === lastQuery) return;
            lastQuery = q;
            if (q.length < 2) { closeList(); return; }
            fetch(suggestUrl + "&q=" + encodeURIComponent(q), { headers: { "X-Requested-With": "fetch" } })
                .then(function (r) { return r.ok ? r.json() : { suggestions: [] }; })
                .then(function (data) { if (input.value.trim() === q) render(data.suggestions || [], q); })
                .catch(closeList);
        }

        input.addEventListener("input", function () {
            clearTimeout(timer);
            timer = setTimeout(fetchSuggestions, 180);
        });

        input.addEventListener("keydown", function (e) {
            if (list.hidden) return;
            var lis = list.querySelectorAll("li");
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                active = (active + (e.key === "ArrowDown" ? 1 : -1) + lis.length) % lis.length;
                lis.forEach(function (li, i) { li.classList.toggle("active", i === active); });
            } else if (e.key === "Enter" && active >= 0) {
                e.preventDefault();
                go(items[active]);
            } else if (e.key === "Escape") {
                closeList();
            }
        });

        list.addEventListener("mousedown", function (e) {
            var li = e.target.closest("li");
            if (li) { e.preventDefault(); go(items[+li.dataset.i]); }
        });

        input.addEventListener("blur", function () { setTimeout(closeList, 120); });

        /* ---------- image panel ---------- */
        function setPanel(open) {
            panel.hidden = !open;
            camera.setAttribute("aria-expanded", open ? "true" : "false");
            if (open) closeList();
        }

        camera.addEventListener("click", function () { setPanel(panel.hidden); });
        root.querySelector(".fh-panel-close").addEventListener("click", function () { setPanel(false); });

        document.addEventListener("click", function (e) {
            if (!panel.hidden && !root.contains(e.target)) setPanel(false);
        });
        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape") setPanel(false);
        });

        function submitImage() {
            if (!fileInput.files.length) return;
            var f = fileInput.files[0];
            if (!/^image\/(jpeg|png|webp)$/.test(f.type)) {
                alert("Please choose a JPG, PNG or WEBP image.");
                fileInput.value = "";
                return;
            }
            if (f.size > 5 * 1024 * 1024) {
                alert("Image must be 5 MB or smaller.");
                fileInput.value = "";
                return;
            }
            drop.classList.add("busy");
            drop.querySelector(".fh-drop-idle").hidden = true;
            drop.querySelector(".fh-drop-busy").hidden = false;
            imageForm.submit();
        }

        fileInput.addEventListener("change", submitImage);

        ["dragenter", "dragover"].forEach(function (ev) {
            drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.add("over"); });
        });
        ["dragleave", "drop"].forEach(function (ev) {
            drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.remove("over"); });
        });
        drop.addEventListener("drop", function (e) {
            if (e.dataTransfer && e.dataTransfer.files.length) {
                fileInput.files = e.dataTransfer.files;
                submitImage();
            }
        });

        // Allow pasting an image (Ctrl+V) while the panel is open.
        document.addEventListener("paste", function (e) {
            if (panel.hidden || !e.clipboardData) return;
            var file = Array.prototype.find.call(e.clipboardData.files, function (f) {
                return f.type.indexOf("image/") === 0;
            });
            if (file) {
                var dt = new DataTransfer();
                dt.items.add(file);
                fileInput.files = dt.files;
                submitImage();
            }
        });
    });
})();
