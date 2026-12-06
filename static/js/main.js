
document.addEventListener("DOMContentLoaded", function () {
    const messages = document.querySelectorAll(".messages p");

    messages.forEach(function (message) {
        message.setAttribute("role", "status");
    });
});
