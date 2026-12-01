"use strict";
(function () {
    document.querySelectorAll(".auth-password-toggle").forEach(function (button) {
        const input = document.getElementById(button.getAttribute("aria-controls"));
        if (!input) return;
        button.hidden = false;
        button.addEventListener("click", function () {
            const show = input.type === "password";
            input.type = show ? "text" : "password";
            button.textContent = show ? "Скрыть" : "Показать";
            button.setAttribute("aria-label", show ? "Скрыть пароль" : "Показать пароль");
            button.setAttribute("aria-pressed", String(show));
        });
    });
}());
