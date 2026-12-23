// *** PRINT AND EXPORT - Select Print and Export Options ***
(function () {
  function getElement(id) {
    return document.getElementById(id);
  }

  function getFilenameFromContentDisposition(
    contentDisposition,
    fallbackFilename,
  ) {
    const fallback = fallbackFilename || "iMomir_export";

    if (!contentDisposition) {
      return fallback;
    }

    const utfMatch = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
    if (utfMatch && utfMatch[1]) {
      try {
        return (
          decodeURIComponent(utfMatch[1].replace(/"/g, "").trim()) || fallback
        );
      } catch (error) {
        return utfMatch[1].replace(/"/g, "").trim() || fallback;
      }
    }

    const normalMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
    if (normalMatch && normalMatch[1]) {
      return normalMatch[1].trim() || fallback;
    }

    return fallback;
  }

  function getErrorTextFromResponse(response, fallbackMessage) {
    return response.text().then(function (rawText) {
      const cleanText = String(rawText || "").trim();

      if (cleanText) {
        return cleanText;
      }

      return fallbackMessage || "Print / Export failed.";
    });
  }

  function initPrintExportModal(config) {
    config = config || {};

    const openButton = getElement(
      config.openButtonId || "deckbuilderOpenPrintExportButton",
    );
    const modal = getElement("printExportModal");
    const backdrop = getElement("printExportBackdrop");
    const closeButton = getElement("printExportCloseButton");
    const form = getElement("printExportForm");
    const printButton = getElement("printExportPrintButton");
    const exportZipButton = getElement("printExportExportZipButton");
    const settingsToggle = getElement("printExportSettingsToggle");
    const settingsPanel = getElement("printExportSettingsPanel");
    const subtitle = modal
      ? modal.querySelector(".campaign-add-pack-subtitle")
      : null;
    const progressUrl = modal
      ? String(modal.dataset.progressUrl || "").trim()
      : "";

    const statusPanel = getElement("printExportStatusPanel");
    const statusTitle = getElement("printExportStatusTitle");
    const statusMessage = getElement("printExportStatusMessage");
    const statusOpenPdfButton = getElement("printExportStatusOpenPdfButton");
    const statusDownloadPdfButton = getElement(
      "printExportStatusDownloadPdfButton",
    );
    const statusCloseButton = getElement("printExportStatusCloseButton");

    const stepPrepare = getElement("printExportStatusStepPrepare");
    const stepGenerate = getElement("printExportStatusStepGenerate");
    const stepDeliver = getElement("printExportStatusStepDeliver");
    const stepComplete = getElement("printExportStatusStepComplete");

    let activePrintUrl = config.printUrl || "";
    let activeExportZipUrl = config.exportZipUrl || "";
    let activeExtraFormFields = {};
    const printTuning = window.DeckadencePrintTuning?.init({
      form,
      getSelectionForm: function () {
        const data = new FormData(form);
        appendExtraFormFields(data);
        data.set("print_url", new URL(activePrintUrl, window.location.href).pathname);
        return data;
      },
    });

    const defaultSubtitleText = subtitle
      ? String(subtitle.textContent || "").trim()
      : "";

    let activePdfObjectUrl = "";
    let activePdfFilename = "";
    let progressPollTimer = 0;
    let progressPollInFlight = false;
    let activeProgressId = "";

    const labelLocation = getElement("printExportLabelLocation");
    const labelLocationRow = getElement("printExportLabelLocationRow");
    const backLabelNote = getElement("printExportBackLabelNote");
    const labelsCheckbox = form && form.querySelector('input[type="checkbox"][name="show_print_export_labels"]');
    const foilCheckbox = form && form.querySelector('input[type="checkbox"][name="include_foil_overlay"]');
    const foilIntensity = getElement("printFoilIntensity");
    const foilIntensityRow = getElement("printFoilIntensityRow");
    const foilIntensityValue = getElement("printFoilIntensityValue");
    const spotFoilCheckbox = form && form.querySelector('input[type="checkbox"][name="include_spot_foil"]');
    const glossCheckbox = form && form.querySelector('input[type="checkbox"][name="include_gloss"]');
    const effectCheckboxes = form ? [...form.querySelectorAll('input[type="checkbox"][name="include_effect1"], input[type="checkbox"][name="include_effect2"]')] : [];
    const pdfVersion = getElement("printPdfVersion");
    let pdfVersionChanged = false;
    pdfVersion?.addEventListener("change", () => { pdfVersionChanged = true; });
    const effectChoicesChanged=new Set();
    effectCheckboxes.forEach(field=>{
      if(spotFoilCheckbox)spotFoilCheckbox.closest('label').before(field.closest('label'));
      field.addEventListener('change',()=>effectChoicesChanged.add(field.name));
    });
    const separateEffects = getElement("printSeparateEffects");
    const separateEffectsRow = getElement("printSeparateEffectsRow");
    if (separateEffectsRow && effectCheckboxes.length) effectCheckboxes.at(-1).closest('label').after(separateEffectsRow);
    const spotFoilOptions = getElement("printSpotFoilOptions");
    const cmykProfile = getElement("printCmykProfile");
    const spotWorkflow = getElement("printSpotFoilWorkflow");
    const spotLayer = getElement("printSpotFoilLayer"), spotName = getElement("printSpotFoilName");
    const spotOutput = getElement("printSpotFoilOutput"), spotTone = getElement("printSpotFoilTone");
    const spotHint = getElement("printSpotFoilWorkflowHint"), spotRetry = getElement("printSpotFoilRetry");
    const whiteInverse = getElement("printWhiteInverseLayer");
    const inkjetOptions=getElement('printInkjetFoilOptions'), inkjetWhite=getElement('printInkjetWhiteFoil'), inkjetPercent=getElement('printInkjetPercentFoil');
    let spotData = null, spotLoading = false, spotLoadVersion = 0;
    function syncSpotFields() {
      const enabled = Boolean((spotFoilCheckbox?.checked || glossCheckbox?.checked) && spotData);
      const inkjet=spotWorkflow?.value==='standard_inkjet';
      if(inkjetOptions)inkjetOptions.hidden=!inkjet||!spotFoilCheckbox?.checked;
      if(inkjetWhite)inkjetWhite.disabled=!enabled||!inkjet||!spotFoilCheckbox?.checked;
      if(inkjetPercent)inkjetPercent.disabled=!enabled||!inkjet||!spotFoilCheckbox?.checked||!inkjetWhite?.checked;
      const details=getElement('printSpotInkDetails');if(details)details.hidden=inkjet;
      for (const field of [spotWorkflow, spotOutput, spotTone, cmykProfile]) if (field) field.disabled = !enabled;
      if (spotOutput) {
        const needsArtwork = Boolean(inkjet || glossCheckbox?.checked || effectCheckboxes.some(field=>field.checked));
        spotOutput.querySelector('option[value="spot_pdf"]').textContent=inkjet?'Artwork + editable white foil layer':'Artwork + named spot layers';
        spotOutput.querySelector('option[value="mask_pdf"]').disabled = needsArtwork;
        if (needsArtwork) spotOutput.value = "spot_pdf";
      }
      if (spotLayer) spotLayer.disabled = !enabled || inkjet || !spotFoilCheckbox?.checked;
      if (spotName) spotName.disabled = !enabled || inkjet || !spotFoilCheckbox?.checked || spotOutput.value !== "spot_pdf";
      if (whiteInverse) whiteInverse.disabled = !enabled || inkjet || !spotFoilCheckbox?.checked || spotOutput.value !== "spot_pdf";
      if(cmykProfile){const visible=!inkjet||glossCheckbox?.checked;cmykProfile.hidden=!visible;cmykProfile.disabled=!enabled||!visible;form.querySelector('label[for="printCmykProfile"]').hidden=!visible;}
    }
    function chooseSpotWorkflow() {
      if (!spotData) return;
      const preset = spotData.workflows.find(item => item.id === spotWorkflow.value);
      const profile = spotData.preferences.profiles[preset.id];
      if(preset.id==='standard_inkjet'){inkjetWhite.checked=profile.add_white_foil_layer===true;inkjetPercent.value=profile.percent_foil??12;}
      spotLayer.replaceChildren(...preset.layer_types.map(value => new Option(spotData.layer_types[value], value)));
      spotLayer.value = profile.layer_type; spotName.value = profile.spot_name;
      spotOutput.value = ["spot_pdf", "mask_pdf"].includes(profile.output_format) ? profile.output_format : "spot_pdf";
      const solid = preset.mask_tones.length === 1;
      spotTone.querySelector('option[value="grayscale"]').disabled = solid;
      spotTone.value = solid ? "binary" : "grayscale";
      spotHint.textContent = preset.description;
      syncSpotFields();
    }
    async function loadSpotWorkflows() {
      if (!spotWorkflow || spotData || spotLoading) return;
      const version = ++spotLoadVersion; spotLoading = true;
      spotHint.textContent = "Loading print workflows…"; spotRetry.hidden = true; syncSpotFields();
      try {
        const response = await fetch(spotFoilOptions.dataset.workflowsUrl);
        const data = await response.json();
        if (!response.ok || !data?.ok || !data.workflows?.length || !data.preferences?.profiles) throw new Error();
        if (version !== spotLoadVersion) return;
        spotData = data;
        if (pdfVersion && !pdfVersionChanged) pdfVersion.value = data.preferences.pdf_version || "1.5";
        if (cmykProfile) {
          const selected = data.preferences.cmyk_profile || "";
          cmykProfile.replaceChildren(new Option("None", ""), ...(data.icc_profiles || []).map(profile => new Option(profile.label + " — " + profile.id, profile.id)));
          if (selected && ![...cmykProfile.options].some(option => option.value === selected)) cmykProfile.add(new Option(selected + " (missing)", selected));
          cmykProfile.value = selected;
        }
        effectCheckboxes.forEach(field=>{
          const checked=data.preferences[field.name+'_default']!==false;
          const current=field.checked;field.defaultChecked=checked;
          field.checked=effectChoicesChanged.has(field.name)?current:checked;
        });
        spotWorkflow.replaceChildren(...data.workflows.map(item => new Option(item.label, item.id)));
        spotWorkflow.value = data.preferences.active_workflow;
        chooseSpotWorkflow();
        syncFoilIntensity();
      } catch (_) {
        if (version !== spotLoadVersion) return;
        spotData = null; syncSpotFields();
        spotHint.textContent = "Could not load print workflows. Retry before exporting spot ink.";
        spotRetry.hidden = false;
      } finally {if (version === spotLoadVersion) spotLoading = false;}
    }
    spotWorkflow?.addEventListener("change", chooseSpotWorkflow);
    spotOutput?.addEventListener("change", syncSpotFields);
    whiteInverse?.addEventListener("change", syncSpotFields);
    inkjetWhite?.addEventListener('change',syncSpotFields);
    spotRetry?.addEventListener("click", loadSpotWorkflows);
    loadSpotWorkflows();
    form?.addEventListener("reset", () => {
      pdfVersionChanged = false;
      ++spotLoadVersion; spotData = null; spotLoading = false;
      queueMicrotask(syncFoilIntensity);
    });
    function syncFoilIntensity() {
      const effectsEnabled = effectCheckboxes.some(field => field.checked);
      if (separateEffectsRow) separateEffectsRow.hidden = !effectsEnabled;
      if (separateEffects) separateEffects.disabled = !effectsEnabled;
      const spotEnabled = Boolean(spotFoilCheckbox?.checked || glossCheckbox?.checked);
      if (spotFoilOptions) spotFoilOptions.hidden = !spotEnabled;
      if (foilCheckbox) foilCheckbox.disabled = spotEnabled;
      if (foilIntensityRow) foilIntensityRow.hidden = spotEnabled || !foilCheckbox?.checked;
      if (foilIntensity && foilIntensityValue) {
        foilIntensityValue.textContent = foilIntensity.value + "%";
        foilIntensity.setAttribute("aria-valuetext", foilIntensity.value + "%");
      }
      syncSpotFields();
      if (spotEnabled) loadSpotWorkflows();
    }
    if (spotFoilCheckbox) spotFoilCheckbox.addEventListener("change", syncFoilIntensity);
    if (glossCheckbox) glossCheckbox.addEventListener("change", syncFoilIntensity);
    effectCheckboxes.forEach(field=>field.addEventListener("change",syncFoilIntensity));
    if (foilIntensity) {
      try {
        const saved = localStorage.getItem("deckadence.print.foilIntensity");
        if (saved !== null && Number.isFinite(Number(saved))) foilIntensity.value = Math.max(0, Math.min(200, Number(saved)));
      } catch (_) {}
      foilIntensity.defaultValue = foilIntensity.value;
      foilIntensity.addEventListener("input", () => {
        foilIntensity.defaultValue = foilIntensity.value;
        syncFoilIntensity();
        try { localStorage.setItem("deckadence.print.foilIntensity", foilIntensity.value); } catch (_) {}
      });
    }
    if (foilCheckbox) {
      try { const saved = localStorage.getItem("deckadence.print.includeFoilOverlay"); if (saved !== null) foilCheckbox.checked = saved === "1"; } catch (_) {}
      foilCheckbox.defaultChecked = foilCheckbox.checked;
      foilCheckbox.addEventListener("change", () => {
        foilCheckbox.defaultChecked = foilCheckbox.checked;
        syncFoilIntensity();
        try { localStorage.setItem("deckadence.print.includeFoilOverlay", foilCheckbox.checked ? "1" : "0"); } catch (_) {}
      });
    }
    syncFoilIntensity();
    const backsCheckbox = form && form.querySelector('input[type="checkbox"][name="print_card_backs"]');
    const cardBackInput = getElement("printExportCardBack");
    const cardBackButton = form && form.querySelector('[data-card-back-target-input="printExportCardBack"]');
    const labelBackOptions = labelLocation ? JSON.parse(labelLocation.dataset.labelCardBacks || "[]") : [];
    let previousBackKey = null;
    let previousPrintBacks = null;

    function syncLabelLocation() {
      if (!labelLocation || !labelsCheckbox) return;
      const backLabels = labelsCheckbox.checked && labelLocation.value === "custom_card_back";
      labelLocationRow.classList.toggle("hidden", !labelsCheckbox.checked);
      backLabelNote.classList.toggle("hidden", !backLabels);
      if (cardBackButton) cardBackButton.dataset.cardBackSupportsLabelsOnly = backLabels ? "1" : "0";
      if (backLabels) {
        if (previousBackKey === null && cardBackInput) {
          previousBackKey = cardBackInput.value;
          const remembered = labelBackOptions.find(option => option.key === labelLocation.dataset.labelCardBackKey);
          if (remembered) cardBackInput.value = remembered.key;
        }
        if (previousPrintBacks === null && backsCheckbox) previousPrintBacks = backsCheckbox.checked;
        if (cardBackInput && !labelBackOptions.some(option => option.key === cardBackInput.value)) {
          const choice = labelBackOptions.find(option => option.key === labelLocation.dataset.labelCardBackKey) || labelBackOptions[0];
          cardBackInput.value = choice ? choice.key : "";
        }
        if (backsCheckbox) {
          backsCheckbox.checked = true;
          backsCheckbox.disabled = true;
        }
      } else {
        if (cardBackInput && previousBackKey !== null) {
          labelLocation.dataset.labelCardBackKey = cardBackInput.value;
          cardBackInput.value = previousBackKey;
        }
        if (backsCheckbox) {
          backsCheckbox.disabled = false;
          if (previousPrintBacks !== null) backsCheckbox.checked = previousPrintBacks;
        }
        previousBackKey = null;
        previousPrintBacks = null;
      }
      if (cardBackButton && cardBackInput) {
        const selected = labelBackOptions.find(option => option.key === cardBackInput.value);
        cardBackButton.dataset.selectedCardBackKey = cardBackInput.value;
        cardBackButton.title = selected ? "Card Back: " + selected.label : "Choose Card Back";
        cardBackButton.setAttribute("aria-label", cardBackButton.title);
        const caption = cardBackButton.querySelector("span");
        if (caption) caption.textContent = selected ? selected.label : "Choose Card Back";
      }
    }

    if (labelLocation) labelLocation.addEventListener("change", syncLabelLocation);
    if (labelsCheckbox) labelsCheckbox.addEventListener("change", syncLabelLocation);
    if (cardBackInput) cardBackInput.addEventListener("change", function (event) {
      const option = event.detail && event.detail.cardBackOption;
      if (option && option.supports_labels && !labelBackOptions.some(item => item.key === option.key)) {
        labelBackOptions.push(option);
      }
      syncLabelLocation();
    });
    syncLabelLocation();

    function createProgressId() {
      if (window.crypto && typeof window.crypto.randomUUID === "function") {
        return window.crypto.randomUUID();
      }

      return String(Date.now()) + "-" + Math.random().toString(36).slice(2, 14);
    }

    function stopProgressPolling() {
      activeProgressId = "";
      if (progressPollTimer) {
        window.clearInterval(progressPollTimer);
        progressPollTimer = 0;
      }

      progressPollInFlight = false;
    }

    async function pollProgress(progressId) {
      if (!progressUrl || !progressId || progressId !== activeProgressId || progressPollInFlight) {
        return;
      }

      progressPollInFlight = true;

      try {
        const url = new URL(progressUrl, window.location.href);

        url.searchParams.set("job_id", progressId);

        const response = await fetch(url.toString(), {
          headers: {
            Accept: "application/json",
          },
          cache: "no-store",
        });

        if (!response.ok) {
          return;
        }

        const payload = await response.json();

        if (progressId !== activeProgressId || !payload.ok || !payload.found) {
          return;
        }

        updateStatus(
          payload.step || "generate",
          payload.title || "Generating file",
          payload.message || "Working...",
        );
      } catch (error) {
        // Progress is supplemental. Never fail the job
        // because polling failed.
      } finally {
        progressPollInFlight = false;
      }
    }

    function startProgressPolling(progressId) {
      stopProgressPolling();
      activeProgressId = progressId;

      if (!progressUrl || !progressId) {
        return;
      }

      window.setTimeout(function () {
        pollProgress(progressId);
      }, 300);

      progressPollTimer = window.setInterval(function () {
        pollProgress(progressId);
      }, 1000);
    }

    function rememberPrintExportSettings() {
      if (!form) {
        return;
      }

      [
        "show_print_export_labels",
        "silhouette_registration_marks",
        "pdf_cutting_guides",
        "include_pack_label_cards",
        "no_wasted_space_enabled",
        "export_add_bleed",
      ].forEach(function (fieldName) {
        const checkbox = form.querySelector(
          `input[type="checkbox"][name="${fieldName}"]`,
        );

        if (checkbox) {
          checkbox.defaultChecked = checkbox.checked;
        }
      });

      form
        .querySelectorAll('input[type="radio"][name="label_text_mode"]')
        .forEach(function (radio) {
          radio.defaultChecked = radio.checked;
        });

      ["print_template", "pdf_render_resolution", "label_location"].forEach(function (fieldName) {
        const selectElement = form.querySelector(`select[name="${fieldName}"]`);

        if (!selectElement) {
          return;
        }

        Array.from(selectElement.options).forEach(function (option) {
          option.defaultSelected = option.selected;
        });
      });
      if (cardBackInput) {
        if (previousBackKey !== null) {
          labelLocation.dataset.labelCardBackKey = cardBackInput.value;
        } else {
          cardBackInput.defaultValue = cardBackInput.value;
        }
      }
    }

    function showMessage(messageText, isError) {
      if (typeof config.showMessage === "function") {
        config.showMessage(messageText, isError);
        return;
      }

      if (window.iMomirToast) {
        if (isError) {
          window.iMomirToast.error(messageText || "Print / Export failed.");
        } else {
          window.iMomirToast.success(messageText || "Print / Export complete.");
        }
      }
    }

    function setUrls(nextPrintUrl, nextExportZipUrl) {
      activePrintUrl = nextPrintUrl || config.printUrl || "";
      activeExportZipUrl = nextExportZipUrl || config.exportZipUrl || "";
    }

    function setSubtitleText(nextSubtitleText) {
      if (!subtitle) {
        return;
      }

      const cleanSubtitleText = String(nextSubtitleText || "").trim();

      subtitle.textContent = cleanSubtitleText || defaultSubtitleText;
    }

    function setExtraFormFields(extraFormFields) {
      activeExtraFormFields =
        extraFormFields && typeof extraFormFields === "object"
          ? extraFormFields
          : {};
    }

    function appendExtraFormFields(formData) {
      if (!formData) {
        return;
      }

      Object.keys(activeExtraFormFields).forEach(function (fieldName) {
        const rawValue = activeExtraFormFields[fieldName];
        const fieldValues = Array.isArray(rawValue) ? rawValue : [rawValue];

        fieldValues.forEach(function (fieldValue) {
          if (fieldValue === null || fieldValue === undefined) {
            return;
          }

          formData.append(fieldName, String(fieldValue));
        });
      });
    }

    function setModalVisible(isVisible) {
      if (!modal) {
        return;
      }

      modal.classList.toggle("hidden", !isVisible);
      modal.setAttribute("aria-hidden", isVisible ? "false" : "true");
      if (isVisible) printTuning?.beginJob();
      else printTuning?.close();
      config.onVisibilityChange?.(isVisible);
    }

    function setSettingsVisible(isVisible) {
      if (!settingsPanel || !settingsToggle) {
        return;
      }

      settingsPanel.classList.toggle("hidden", !isVisible);
      settingsPanel.setAttribute("aria-hidden", isVisible ? "false" : "true");
      settingsToggle.setAttribute(
        "aria-expanded",
        isVisible ? "true" : "false",
      );
    }

    function setButtonsWorking(isWorking) {
      config.onWorkingChange?.(isWorking);
      const clearPrinted = document.getElementById("printExportClearPrinted");
      if (clearPrinted) clearPrinted.disabled = Boolean(isWorking);
      [printButton, exportZipButton, openButton].forEach(function (button) {
        if (!button) {
          return;
        }

        button.disabled =
          Boolean(isWorking) || button.dataset.originalDisabled === "1";
        button.classList.toggle("action-button-loading", Boolean(isWorking));
      });
    }

    function resetStatusPanel() {
      if (!statusPanel) {
        return;
      }

      statusPanel.classList.add("hidden");
      statusPanel.setAttribute("aria-hidden", "true");
      statusPanel.classList.remove("print-export-status-panel-error");
      statusPanel.classList.remove("print-export-status-panel-complete");

      if (statusTitle) {
        statusTitle.textContent = "Preparing Print / Export";
      }

      if (statusMessage) {
        statusMessage.textContent = "Preparing request...";
      }

      if (statusOpenPdfButton) {
        statusOpenPdfButton.classList.add("hidden");
      }

      if (statusDownloadPdfButton) {
        statusDownloadPdfButton.classList.add("hidden");
      }

      if (statusCloseButton) {
        statusCloseButton.classList.add("hidden");
      }

      setStatusStep("prepare");
    }

    function showStatusPanel() {
      if (!statusPanel) {
        return;
      }

      statusPanel.classList.remove("hidden");
      statusPanel.setAttribute("aria-hidden", "false");
    }

    function setStatusStep(activeStep) {
      const stepLookup = {
        prepare: stepPrepare,
        generate: stepGenerate,
        deliver: stepDeliver,
        complete: stepComplete,
      };

      Object.keys(stepLookup).forEach(function (stepKey) {
        const stepElement = stepLookup[stepKey];

        if (!stepElement) {
          return;
        }

        stepElement.classList.toggle(
          "print-export-status-step-active",
          stepKey === activeStep,
        );
        stepElement.classList.toggle(
          "print-export-status-step-complete",
          ["prepare", "generate", "deliver", "complete"].indexOf(stepKey) <
            ["prepare", "generate", "deliver", "complete"].indexOf(activeStep),
        );
      });
    }

    function updateStatus(activeStep, titleText, messageText) {
      showStatusPanel();
      setStatusStep(activeStep);

      if (statusTitle) {
        statusTitle.textContent = titleText || "Print / Export";
      }

      if (statusMessage) {
        statusMessage.textContent = messageText || "";
      }
    }

    function setStatusComplete(titleText, messageText, showPdfActions) {
      showStatusPanel();
      setStatusStep("complete");

      if (statusPanel) {
        statusPanel.classList.remove("print-export-status-panel-error");
        statusPanel.classList.add("print-export-status-panel-complete");
      }

      if (statusTitle) {
        statusTitle.textContent = titleText || "Complete";
      }

      if (statusMessage) {
        statusMessage.textContent = messageText || "The file is ready.";
      }

      if (statusOpenPdfButton) {
        statusOpenPdfButton.classList.toggle("hidden", !showPdfActions);
      }

      if (statusDownloadPdfButton) {
        statusDownloadPdfButton.classList.toggle("hidden", !showPdfActions);
      }

      if (statusCloseButton) {
        statusCloseButton.classList.remove("hidden");
      }

      setButtonsWorking(false);
    }

    function setStatusError(messageText) {
      showStatusPanel();

      if (statusPanel) {
        statusPanel.classList.remove("print-export-status-panel-complete");
        statusPanel.classList.add("print-export-status-panel-error");
      }

      if (statusTitle) {
        statusTitle.textContent = "Print / Export failed";
      }

      if (statusMessage) {
        statusMessage.textContent = messageText || "Print / Export failed.";
      }

      if (statusOpenPdfButton) {
        statusOpenPdfButton.classList.add("hidden");
      }

      if (statusDownloadPdfButton) {
        statusDownloadPdfButton.classList.add("hidden");
      }

      if (statusCloseButton) {
        statusCloseButton.classList.remove("hidden");
      }

      setButtonsWorking(false);
    }

    function replacePreparedPdf(blob, filename) {
      if (activePdfObjectUrl) {
        try {
          URL.revokeObjectURL(activePdfObjectUrl);
        } catch (error) {
          // Ignore cleanup failures.
        }
      }

      activePdfObjectUrl = URL.createObjectURL(blob);
      activePdfFilename = filename || "Deckadence Print.pdf";
    }

    function downloadBlob(blob, filename) {
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");

      link.href = objectUrl;
      link.download = filename || "iMomir_export.zip";
      link.style.display = "none";

      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);

      window.setTimeout(function () {
        try {
          URL.revokeObjectURL(objectUrl);
        } catch (error) {
          // Ignore cleanup failures.
        }
      }, 60000);
    }

    function openPreparedPdf() {
      if (!activePdfObjectUrl) {
        showMessage("No generated PDF is available to open.", true);
        return false;
      }

      const pdfWindow = window.open(activePdfObjectUrl, "_blank");

      if (!pdfWindow) {
        return false;
      }

      try {
        pdfWindow.opener = null;
      } catch (error) {
        // Ignore opener cleanup failures.
      }

      return true;
    }

    function downloadPreparedPdf() {
      if (!activePdfObjectUrl) {
        showMessage("No generated PDF is available to download.", true);
        return;
      }

      const link = document.createElement("a");

      link.href = activePdfObjectUrl;
      link.download = activePdfFilename || "Deckadence Print.pdf";
      link.style.display = "none";

      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }

    async function runPrintExport(actionType) {
      if (!form) {
        showMessage("Print / Export form was not found.", true);
        return;
      }

      const isExport = actionType === "export";
      if (!isExport) {
        try { await printTuning?.ready(); }
        catch (error) { showMessage(error.message, true); return; }
        if (printButton?.disabled) return;
      }
      if ((spotFoilCheckbox?.checked || glossCheckbox?.checked) && !isExport) {
        if (!spotData) {
          setSettingsVisible(true);
          showMessage("Load a print workflow before exporting spot ink.", true);
          return;
        }
        if (!spotName.disabled && !spotName.value.trim()) {
          setSettingsVisible(true);
          showMessage("Enter a spot channel name for this export.", true);
          return;
        }
      }
      if (!isExport && window.deckadenceCutters) {
        const cutterError = window.deckadenceCutters.validate();
        if (cutterError) {
          showMessage(cutterError, true);
          return;
        }
      }
      syncLabelLocation();
      const actionUrl = isExport ? activeExportZipUrl : activePrintUrl;

      if (!actionUrl) {
        showMessage("Print / Export URL was not configured.", true);
        return;
      }

      resetStatusPanel();

      if (!isExport) {
        setSettingsVisible(false);
      }

      setButtonsWorking(true);

      updateStatus(
        "prepare",
        isExport ? "Preparing Export" : "Preparing PDF",
        "Collecting selected settings...",
      );

      const formData = new FormData(form);
      const progressId = createProgressId();

      formData.set("print_export_action", isExport ? "export" : "print");

      formData.set("print_export_progress_id", progressId);

      appendExtraFormFields(formData);
      rememberPrintExportSettings();
      startProgressPolling(progressId);

      window.setTimeout(function () {
        if (progressId !== activeProgressId) return;
        updateStatus(
          "generate",
          isExport ? "Generating Zip Export" : "Generating PDF",
          isExport
            ? "Rendering card images and building XML files. This may take a while for larger decks."
            : "Rendering card images into a PDF. This may take a while for larger decks.",
        );
      }, 150);

      try {
        const response = await fetch(actionUrl, {
          method: "POST",
          body: formData,
          headers: {
            "X-Requested-With": "XMLHttpRequest",
          },
        });

        stopProgressPolling();

        if (!response.ok) {
          const errorText = await getErrorTextFromResponse(
            response,
            isExport ? "Export to Zip failed." : "Print to PDF failed.",
          );

          throw new Error(errorText);
        }

        updateStatus(
          "deliver",
          isExport ? "Downloading Zip" : "Preparing PDF",
          isExport
            ? "The zip file is ready. Starting download..."
            : "The PDF is ready. Preparing it for you to open or download...",
        );

        const blob = await response.blob();
        if (response.headers.get("X-Card-Tags-Updated") === "1") {
          window.DeckadenceCardTags?.refresh().catch(() => {});
        }

        const contentDisposition =
          response.headers.get("Content-Disposition") || "";
        const fallbackFilename = isExport
          ? "iMomir_image_export.zip"
          : "Deckadence Print.pdf";
        const filename = getFilenameFromContentDisposition(
          contentDisposition,
          fallbackFilename,
        );

        if (isExport) {
          downloadBlob(blob, filename);

          setStatusComplete(
            "Export Complete",
            "The zip export has been downloaded.",
            false,
          );

          showMessage("Export to Zip complete.", false);
          return;
        }

        replacePreparedPdf(blob, filename);

        setStatusComplete(
          "PDF Ready",
          `${filename} is ready. If it does not open automatically, use the buttons below.`,
          true,
        );

        openPreparedPdf();
        showMessage("PDF generated.", false);
      } catch (error) {
        stopProgressPolling();
        console.error(error);
        setStatusError(error.message || "Print / Export failed.");
      }
    }

    function bindEvents() {
      const clearPrinted = document.getElementById("printExportClearPrinted");
      clearPrinted?.addEventListener("click", async () => {
        if (!confirm("Clear the Printed tag from every card in the app? Other tags will stay in place.")) return;
        clearPrinted.disabled = true;
        try {
          const result = await window.DeckadenceCardTags.clearPrinted();
          showMessage("Cleared Printed from " + result.cleared_count + " card(s) across the app.", false);
        } catch (error) {showMessage(error.message, true);}
        finally {clearPrinted.disabled = false;}
      });
      if (openButton) {
        openButton.addEventListener("click", function (event) {
          event.preventDefault();
          event.stopPropagation();

          setSubtitleText("");
          setExtraFormFields(null);

          if (form) {
            previousBackKey = null;
            previousPrintBacks = null;
            if (backsCheckbox) backsCheckbox.disabled = false;
            form.reset();
            syncFoilIntensity();
          }

          if (typeof config.beforeOpen === "function") {
            config.beforeOpen();
          }

          syncLabelLocation();

          resetStatusPanel();
          setSettingsVisible(false);
          setModalVisible(true);
        });
      }

      if (backdrop) {
        backdrop.addEventListener("click", function () {
          setModalVisible(false);
        });
      }

      if (closeButton) {
        closeButton.addEventListener("click", function () {
          setModalVisible(false);
        });
      }

      if (statusOpenPdfButton) {
        statusOpenPdfButton.addEventListener("click", function () {
          openPreparedPdf();
        });
      }

      if (statusDownloadPdfButton) {
        statusDownloadPdfButton.addEventListener("click", function () {
          downloadPreparedPdf();
        });
      }

      if (statusCloseButton) {
        statusCloseButton.addEventListener("click", function () {
          resetStatusPanel();
        });
      }

      if (settingsToggle) {
        settingsToggle.addEventListener("click", function () {
          const shouldOpen = settingsPanel
            ? settingsPanel.classList.contains("hidden")
            : true;

          setSettingsVisible(shouldOpen);
        });
      }

      if (printButton) {
        printButton.addEventListener("click", function () {
          runPrintExport("print");
        });
      }

      if (exportZipButton) {
        exportZipButton.addEventListener("click", function () {
          runPrintExport("export");
        });
      }

      [printButton, exportZipButton].forEach(function (button) {
        if (!button) {
          return;
        }

        if (button.disabled) {
          button.dataset.originalDisabled = "1";
        }
      });
    }

    bindEvents();

    return {
      open: function (options) {
        options = options || {};

        if (options.printUrl || options.exportZipUrl) {
          setUrls(options.printUrl || "", options.exportZipUrl || "");
        }

        setSubtitleText(options.subtitle || "");
        setExtraFormFields(options.extraFormFields || null);

        if (form) {
          previousBackKey = null;
          previousPrintBacks = null;
          if (backsCheckbox) backsCheckbox.disabled = false;
          form.reset();
            syncFoilIntensity();
        }

        if (typeof options.beforeOpen === "function") {
          options.beforeOpen();
        }

        syncLabelLocation();

        resetStatusPanel();
        setSettingsVisible(false);
        setModalVisible(true);
      },
      close: function () {
        setModalVisible(false);
      },
      setUrls: setUrls,
      isOpen: function () {
        return Boolean(modal && !modal.classList.contains("hidden"));
      },
    };
  }

  window.iMomirPrintExportModal = {
    init: initPrintExportModal,
  };
})();
