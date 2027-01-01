"use strict";

function open_training_material(event, link) {
    if (!/\.(jpe?g|png|gif|webp)$/i.test(link.dataset.filename)) return;
    event.preventDefault();

    const container = document.createElement("div");
    const image = document.createElement("img");
    const error = document.createElement("p");
    image.alt = link.textContent.trim();
    image.style.maxWidth = "100%";
    image.style.maxHeight = "75vh";
    error.className = "text-danger";
    image.addEventListener("error", function () {
        image.hidden = true;
        error.textContent = "The image could not be displayed.";
    });
    image.src = link.href;
    container.append(image, error);
    Swal.fire({
        titleText: image.alt,
        html: container,
        width: "min(90vw, 960px)",
        showConfirmButton: false,
        showCloseButton: true,
    });
}

function play_training_video(button) {
    const container = document.createElement("div");
    const video = document.createElement("video");
    const error = document.createElement("p");
    video.controls = true;
    video.playsInline = true;
    video.preload = "metadata";
    video.style.width = "100%";
    video.setAttribute("controlsList", "nodownload");
    video.src = button.dataset.videoUrl;
    error.className = "text-danger";
    video.addEventListener("error", function () {
        error.textContent = "The video could not be played. Its format may not be supported by this browser.";
    });
    container.append(video, error);
    Swal.fire({
        titleText: button.textContent.trim(),
        html: container,
        width: "min(90vw, 960px)",
        showConfirmButton: false,
        showCloseButton: true,
        didClose: function () {
            video.pause();
            video.removeAttribute("src");
            video.load();
        },
    });
}

function create_training() {
    Swal.fire({
        title: "New Training Material",
        html: document.getElementById("create-training-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Create",
        allowOutsideClick: false,
        didOpen: function () {
            const form = document.getElementById("create-training-form");
            const type = form.elements.file_type;
            const file = form.elements.file;
            const updateFileTypes = function () {
                file.accept = type.value === "Video"
                    ? ".mp4,.m4v,.mov,.webm,.avi"
                    : ".pdf,.docx,.xlsx,.pptx,.jpg,.jpeg,.png,.gif,.webp";
            };
            type.addEventListener("change", function () {
                file.value = "";
                updateFileTypes();
            });
            updateFileTypes();
        },
        preConfirm: function () {
            const form = document.getElementById("create-training-form");
            if (!form.reportValidity()) return false;
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

const trainingCreateState = document.getElementById("training-create-state");
if (trainingCreateState && trainingCreateState.dataset.open === "true") create_training();
