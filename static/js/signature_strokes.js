/* signature_pad/static/signature_pad/js/signature_pad_widget.js */
document.addEventListener("DOMContentLoaded", () => {
  if (typeof SignaturePad === "undefined") {
    console.error("SignaturePad is not available");
    return;
  }

  const signaturePads = {};

  // Define allowed options with their correct casing
  const allowedOptions = {
    signaturePadDotsize: "dotSize",
    signaturePadMinwidth: "minWidth",
    signaturePadMaxwidth: "maxWidth",
    signaturePadBackgroundcolor: "backgroundColor",
    signaturePadPencolor: "penColor",
  };

  document.querySelectorAll('.signature-pad-wrapper canvas[id$="-pad"]').forEach((canvas) => {
    const container = canvas.closest(".signature-pad-container");
    const wrapper = canvas.closest(".signature-pad-wrapper");
    const input = container.querySelector('input[type="hidden"]');
    const clearButton = container.querySelector(".signature-pad-clear-button");

    // Get signature pad options from data attributes
    const options = {};

    // Check only for our allowed options
    Object.keys(allowedOptions).forEach((datasetKey) => {
      if (datasetKey in canvas.dataset) {
        const optionName = allowedOptions[datasetKey];
        let value = canvas.dataset[datasetKey];

        // Parse values appropriately
        if (!isNaN(value) && value.trim() !== "") {
          value = parseFloat(value);
        } else if (value === "true") {
          value = true;
        } else if (value === "false") {
          value = false;
        }

        options[optionName] = value;
      }
    });

    function updateValidity() {
      const form = canvas.closest("form");
      form.dataset.signatureValid = String(!signaturePads[canvas.id].isEmpty());
      form.dispatchEvent(new Event('form-validation'));
    }

    let previousWidth, previousHeight, signatureReference;

    // Function to resize the canvas
    function resizeCanvas() {
      // Save current signature as data
      let signatureData = null;
      if (signaturePads[canvas.id] && !signaturePads[canvas.id].isEmpty()) {
        signatureData = signaturePads[canvas.id].toData();
      }

      // Get the display size of the canvas from its parent wrapper
      const containerWidth = wrapper.clientWidth;
      const containerHeight = wrapper.clientHeight;
      if (!containerWidth || !containerHeight) return;
      if (signatureData && !signatureReference && previousWidth && previousHeight) {
        signatureReference = {data: signatureData, width: previousWidth, height: previousHeight};
      }
      if (signatureData && signatureReference) {
        // Preserve the drawing's proportions and keep every point visible after
        // rotation or a viewport resize. Letterbox rather than stretching it.
        const scale = Math.min(containerWidth / signatureReference.width, containerHeight / signatureReference.height);
        const offsetX = (containerWidth - signatureReference.width * scale) / 2;
        const offsetY = (containerHeight - signatureReference.height * scale) / 2;
        signatureData = signatureReference.data.map(stroke => {
          const resized = {...stroke, points: stroke.points.map(point => ({...point,
            x: point.x * scale + offsetX, y: point.y * scale + offsetY}))};
          for (const key of ['minWidth', 'maxWidth', 'dotSize']) {
            if (typeof stroke[key] === 'number') resized[key] = stroke[key] * scale;
          }
          return resized;
        });
      }
      previousWidth = containerWidth;
      previousHeight = containerHeight;

      // For high-DPI displays, adjust the canvas size
      const dpr = window.devicePixelRatio || 1;

      // Set canvas internal dimensions scaled for DPI
      canvas.width = containerWidth * dpr;
      canvas.height = containerHeight * dpr;

      // Scale the context for retina displays
      const ctx = canvas.getContext("2d");
      ctx.scale(dpr, dpr);

      // If we have an existing signature pad instance, clear it
      if (signaturePads[canvas.id]) {
        signaturePads[canvas.id].clear();
      } else {
        // Initialize a new signature pad with options
        signaturePads[canvas.id] = new SignaturePad(canvas, options);
      }

      // Restore the saved signature data if there was any
      if (signatureData && signatureData.length > 0) {
        signaturePads[canvas.id].fromData(signatureData);
      }
      updateValidity();
    }

    // Initial resize and setup
    resizeCanvas();
    signaturePads[canvas.id].addEventListener("endStroke", () => {
      signatureReference = {data: signaturePads[canvas.id].toData(), width: previousWidth, height: previousHeight};
      updateValidity();
    });

    // Add resize event listener with debounce
    let resizeTimer;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(resizeCanvas, 250);
    });

    // Handle orientation change on mobile
    window.addEventListener("orientationchange", () => {
      setTimeout(resizeCanvas, 500);
    });

    // Handle form submission
    canvas.closest("form").addEventListener("submit", () => {
      if (!signaturePads[canvas.id].isEmpty()) {
        const width = canvas.width / (window.devicePixelRatio || 1);
        const height = canvas.height / (window.devicePixelRatio || 1);
        const strokes = signaturePads[canvas.id].toData().map(stroke =>
          stroke.points.map(point => [Math.max(0, Math.min(1, point.x / width)),
            Math.max(0, Math.min(1, point.y / height))]));
        const form = canvas.closest("form");
        form.elements.strokes.value = JSON.stringify(strokes);
        form.elements.stroke_aspect_ratio.value = width / height;
        input.value = "";
      } else {
        input.value = "";
      }
    });

    // Handle clear button
    clearButton.addEventListener("click", () => {
      signaturePads[canvas.id].clear();
      signatureReference = null;
      input.value = "";
      canvas.closest("form").elements.strokes.value = "";
      updateValidity();
    });

    // Prevent scrolling on mobile when signing
    canvas.addEventListener(
      "touchstart",
      (e) => {
        if (e.cancelable) {
          e.preventDefault();
        }
      },
      { passive: false }
    );
  });
});
