// *** ALTERNATE IMAGES - Select and Manage Card Artwork ***
window.iMomirImageUrl = function (rawUrl) {
  if (!rawUrl) return "";

  const url = new URL(rawUrl, window.location.href);
  const owner = document.getElementById("alternateImageOverlay");

  if (
    url.origin === window.location.origin &&
    /^\/chaos-card-image(?:-preview)?\//.test(url.pathname) &&
    !url.searchParams.has("image_scope_id") &&
    !url.searchParams.has("image_owner_kind") &&
    owner?.dataset.imageOwnerKind
  ) {
    url.searchParams.set("image_owner_kind", owner.dataset.imageOwnerKind);
    url.searchParams.set("image_owner_id", owner.dataset.imageOwnerId);
  }

  return url.toString();
};

for (const button of document.querySelectorAll(
  "[data-image-isolation-toggle]",
)) {
  button.addEventListener("click", async function () {
    if (button.disabled) return;

    const turnOn = button.getAttribute("aria-checked") !== "true";
    const label = button.querySelector("[data-isolation-label]");
    const previousLabel = label.textContent;
    let saved = false;
    button.disabled = true;

    const message = turnOn
      ? "Copy the current alternate image choices for this collection. Changes will apply only here, " +
        "and cards added later won't use shared alternate images. Standard and accepted upscaled " +
        "images remain shared. Turning this off discards the separate image choices."
      : "Discard this collection's separate image choices and return to shared images?";

    try {
      const confirmed = window.iMomirConfirm?.show
        ? await window.iMomirConfirm.show({
            title: turnOn
              ? "Turn Image Isolation On?"
              : "Turn Image Isolation Off?",
            message: message,
            confirmText: turnOn ? "Turn On" : "Turn Off and Discard Settings",
            cancelText: "Cancel",
            danger: !turnOn,
          })
        : window.confirm(message);

      if (!confirmed) return;

      label.textContent = turnOn ? "Copying images…" : "Clearing settings…";
      button.setAttribute("aria-busy", "true");

      const response = await fetch(
        turnOn ? button.dataset.enableUrl : button.dataset.disableUrl,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Requested-With": "XMLHttpRequest",
          },
          body: JSON.stringify({
            confirm: true,
            expected_scope: button.dataset.scopeToken,
            expected_epoch: Number(button.dataset.isolationEpoch),
          }),
        },
      );
      const result = await response.json();
      if (!response.ok || !result.ok) {
        throw new Error(
          result.message || "Image isolation could not be changed.",
        );
      }

      button.setAttribute(
        "aria-checked",
        result.image_scope_id ? "true" : "false",
      );
      button.dataset.scopeToken = result.image_scope_id || "global";
      label.textContent = result.image_scope_id
        ? "Isolation On"
        : "Isolation Off";
      saved = true;
      if (result.cleanup?.error || result.cleanup?.pending_files) {
        window.alert(
          "Isolation changed successfully. Some unused image files could not " +
            "be deleted yet. Cleanup will retry during normal app activity; " +
            "details are in the application log.",
        );
      }
      window.location.reload();
    } catch (error) {
      window.alert(error.message || String(error));
    } finally {
      button.removeAttribute("aria-busy");
      if (!saved) {
        button.disabled = false;
        label.textContent = previousLabel;
        button.focus();
      }
    }
  });
}
(function () {
  const alternateOverlay = document.getElementById("alternateImageOverlay");
  const alternateBackdrop = document.getElementById("alternateImageBackdrop");
  const alternateCloseButton = document.getElementById(
    "alternateImageCloseButton",
  );
  const alternateForm = document.getElementById("alternateImageForm");
  const alternateCardUuidInput = document.getElementById(
    "alternateImageCardUuid",
  );
  const alternateCardName = document.getElementById("alternateImageCardName");
  const alternateIsolationBadge = document.getElementById(
    "alternateImageIsolationBadge",
  );
  const alternateMessage = document.getElementById("alternateImageMessage");
  const alternatePreviewImage = document.getElementById(
    "alternateImagePreview",
  );
  const alternatePreviewEmpty = document.getElementById(
    "alternateImagePreviewEmpty",
  );
  const alternatePreviewCaption = document.getElementById(
    "alternateImagePreviewCaption",
  );
  const alternateActiveSource = document.getElementById(
    "alternateImageActiveSource",
  );
  const alternateSourceList = document.getElementById(
    "alternateImageSourceList",
  );
  const alternateSourceComposer = document.getElementById(
    "alternateImageSourceComposer",
  );
  const alternateExportFrameTemplate = document.getElementById(
    "alternateImageExportFrameTemplate",
  );
  const alternateSaveFrameButton = document.getElementById(
    "alternateImageSaveFrameButton",
  );
  const alternateAddButton = document.getElementById("alternateImageAddButton");
  const alternateReplaceButton = document.getElementById("alternateImageReplaceButton");
  const alternateCancelReplaceButton = document.getElementById("alternateImageCancelReplaceButton");
  const alternateDeleteCustomRow = document.getElementById("alternateImageDeleteCustomRow");
  const alternateDeleteCustomButton = document.getElementById("alternateImageDeleteCustomButton");
  const customCardDeleteModal = document.getElementById("customCardDeleteModal");
  const customCardDeleteInput = document.getElementById("customCardDeleteConfirmInput");
  const customCardDeleteConfirm = document.getElementById("customCardDeleteConfirmButton");
  const customCardDeleteCancel = document.getElementById("customCardDeleteCancelButton");
  const customCardDeleteClose = document.getElementById("customCardDeleteCloseButton");
  const customCardDeleteError = document.getElementById("customCardDeleteError");
  let customCardDeleteInProgress = false;
  let currentAlternatePayload = null;
  let replacingCustomImage = false;
  let editingFace = "front";
  let customBackDraft = false;
  let faceDrafts = {};
  const faceTabs = document.getElementById("alternateImageFaceTabs");
  const addBackButton = document.getElementById("alternateImageAddBack");
  const standardBackButton = document.getElementById("alternateImageStandardBack");
  const alternateFaceKind = document.getElementById("alternateImageFaceKind");
  const alternateFaceKindRow = document.getElementById(
    "alternateImageFaceKindRow",
  );
  const alternateFaceKindSingleOption = document.getElementById(
    "alternateImageFaceKindSingleOption",
  );
  const alternateFaceKindFrontOption = document.getElementById(
    "alternateImageFaceKindFrontOption",
  );
  const alternateFaceKindBackOption = document.getElementById(
    "alternateImageFaceKindBackOption",
  );
  const alternateFileInput = document.getElementById("alternateImageFile");
  const alternateLocalPathInput = document.getElementById(
    "alternateImageLocalPath",
  );
  const alternateNotesInput = document.getElementById("alternateImageNotes");
  const alternateRemoveBleedInput = document.getElementById(
    "alternateImageRemoveBleed",
  );
  const alternateFoilRow = document.getElementById("alternateImageFoilRow");
  const alternateFoilInput = document.getElementById("alternateImageFoil");

  let currentActiveAlternateSourceId = null;

  const alternateSourceType = document.getElementById(
    "alternateImageSourceType",
  );
  const alternateSourceNameInput = document.getElementById(
    "alternateImageSourceName",
  );
  const alternateExternalUrlInput = document.getElementById(
    "alternateImageExternalUrl",
  );

  const alternateExternalUrlFields = Array.from(
    document.querySelectorAll(".alternate-source-field-external-url"),
  );
  const alternateUploadFileFields = Array.from(
    document.querySelectorAll(".alternate-source-field-upload-file"),
  );
  const alternateLocalFileFields = Array.from(
    document.querySelectorAll(".alternate-source-field-local-file"),
  );

  const alternateRemoveBleedPreferenceKey =
    "deckadence.alternateImage.removeBleed";

  let currentAlternateCardUuid = "";
  let currentAlternateCardName = "";
  let currentFoilUpdateUrl = "";
  let currentAlternatePreviewObjectUrl = "";
  let alternateExternalPreviewTimer = null;

  let currentImageScopeToken = null;
  let currentImagePreviewUrl = "";
  let currentImagePreviewVersion = "";
  let alternateModalVersion = 0;
  let alternateMutationPending = false;
  let cardPickerOverlay = null;
  let cardPickerBusy = false;
  const browseCardsButton = document.getElementById("alternateImageBrowseCardsButton");

  function alternateRequestUrl(path, writing) {
    const url = new URL(path, window.location.href);
    const ownerKind = alternateOverlay.dataset.imageOwnerKind || "";
    const ownerId = alternateOverlay.dataset.imageOwnerId || "";
    if (ownerKind || ownerId) {
      url.searchParams.set("image_owner_kind", ownerKind);
      url.searchParams.set("image_owner_id", ownerId);
    }
    url.searchParams.set("card_uuid", currentAlternateCardUuid);
    if (writing) {
      if (!currentImageScopeToken)
        throw new Error("Wait for the image library to load before saving.");
      url.searchParams.set("expected_scope", currentImageScopeToken);
    }
    return url.toString();
  }

  function updateAlternateIndicators(cardUuid, state) {
    const selector =
      '.alternate-image-button[data-card-uuid="' + CSS.escape(cardUuid) + '"]';
    document.querySelectorAll(selector).forEach(function (button) {
      button.classList.toggle(
        "custom-draft-alternate-image-active",
        Boolean(state.hasAlternateSource),
      );
      button.dataset.hasAlternateSource = state.hasAlternateSource ? "1" : "0";
    });
  }

  async function saveAlternateChange(path, options) {
    if (alternateMutationPending) return null;
    const cardUuid = currentAlternateCardUuid;
    const version = alternateModalVersion;
    try {
      const requestUrl = alternateRequestUrl(path, true);
      alternateMutationPending = true;
      alternateOverlay.setAttribute("aria-busy", "true");
      const response = await fetch(requestUrl, {
        ...options,
        method: "POST",
        headers: { Accept: "application/json", ...(options.headers || {}) },
      });
      const payload = await response.json();
      if (!response.ok || !payload.ok)
        throw new Error(
          payload.message || "Could not save alternate image settings.",
        );
      if (
        version !== alternateModalVersion ||
        cardUuid !== currentAlternateCardUuid
      )
        return null;
      renderAlternateSources(payload);
      const state = getAlternateStateFromPayload(payload);
      updateAlternateIndicators(cardUuid, state);
      refreshTrackedCardImages(cardUuid, "alternate-source", state);
      showAlternateMessage(
        payload.message || "Alternate image settings saved.",
        false,
      );
      return payload;
    } catch (error) {
      showAlternateMessage(error.message || String(error), true);
      return null;
    } finally {
      alternateMutationPending = false;
      alternateOverlay.removeAttribute("aria-busy");
    }
  }

  function getDomainFromUrl(rawUrl) {
    try {
      const parsedUrl = new URL(rawUrl);
      return parsedUrl.hostname.replace(/^www\./i, "") || "";
    } catch (error) {
      return "";
    }
  }

  function getAlternateFaceTitle(faceKind, card) {
    const cleanFaceKind = String(faceKind || "single")
      .trim()
      .toLowerCase();
    const frontFaceName =
      card && card.front_face_name ? String(card.front_face_name) : "";

    const backFaceName =
      card && card.back_face_name ? String(card.back_face_name) : "";

    if (cleanFaceKind === "front") {
      return frontFaceName || currentAlternateCardName || "Front";
    }

    if (cleanFaceKind === "back") {
      return backFaceName || currentAlternateCardName || "Back";
    }

    return currentAlternateCardName || frontFaceName || "Card";
  }

  function hasTwoFaces() {
    return Boolean(currentAlternatePayload?.card?.is_dual_faced ||
      currentAlternatePayload?.card?.has_custom_back || customBackDraft || editingFace === "back");
  }

  function selectedActiveSource() {
    return currentAlternatePayload?.active_sources?.[editingFace] ||
      (editingFace === "front" ? currentAlternatePayload?.active_source : null);
  }

  function captureFaceDraft() {
    faceDrafts[editingFace] = {
      sourceType: alternateSourceType.value, file: alternateFileInput.files[0] || null,
      url: alternateExternalUrlInput.value, path: alternateLocalPathInput.value,
      bleed: alternateRemoveBleedInput.checked, template: alternateExportFrameTemplate.value,
      sourceName: alternateSourceNameInput.value, notes: alternateNotesInput.value,
      replacing: replacingCustomImage,
    };
  }

  function restoreFaceDraft() {
    alternateFileInput.value = "";
    alternateExternalUrlInput.value = "";
    alternateLocalPathInput.value = "";
    alternateSourceNameInput.value = "";
    alternateNotesInput.value = "";
    alternateSourceType.value = "uploaded_file";
    const draft = faceDrafts[editingFace];
    if (draft) {
      alternateSourceType.value = draft.sourceType;
      alternateExternalUrlInput.value = draft.url;
      alternateLocalPathInput.value = draft.path;
      alternateSourceNameInput.value = draft.sourceName;
      alternateNotesInput.value = draft.notes;
      alternateRemoveBleedInput.checked = draft.bleed;
      alternateExportFrameTemplate.value = draft.template;
      if (draft.file) {
        const transfer = new DataTransfer();
        transfer.items.add(draft.file);
        alternateFileInput.files = transfer.files;
      }
      if (draft.replacing) alternateReplaceButton?.click();
    }
    updateAlternateSourceFieldVisibility();
    updateAlternateImagePreview();
  }

  function selectEditingFace(face) {
    if (!currentAlternatePayload || alternateMutationPending || (face === "back" && !hasTwoFaces())) return;
    if (face === editingFace) return;
    captureFaceDraft();
    editingFace = face;
    showAlternateMessage("", false);
    renderAlternateSources(currentAlternatePayload);
    restoreFaceDraft();
  }

  alternateOverlay?.querySelectorAll("[data-alternate-face]").forEach(button => {
    button.addEventListener("click", () => selectEditingFace(button.dataset.alternateFace));
  });
  faceTabs?.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) || alternateMutationPending) return;
    event.preventDefault();
    const face = event.key === "Home" ? "front" : event.key === "End" ? "back" : editingFace === "front" ? "back" : "front";
    selectEditingFace(face);
    document.getElementById(face === "front" ? "alternateImageFrontTab" : "alternateImageBackTab").focus();
  });
  addBackButton?.addEventListener("click", () => {
    if (!currentAlternatePayload || alternateMutationPending) return;
    customBackDraft = true;
    selectEditingFace("back");
  });
  standardBackButton?.addEventListener("click", async () => {
    if (!currentAlternatePayload || alternateMutationPending) return;
    if (currentAlternatePayload.card.has_custom_back) {
      const payload = await saveAlternateChange(
        "/chaos/cards/" + encodeURIComponent(currentAlternateCardUuid) + "/alternate-sources/standard-back", {},
      );
      if (!payload) return;
    }
    captureFaceDraft();
    customBackDraft = false;
    editingFace = "front";
    renderAlternateSources(currentAlternatePayload);
    restoreFaceDraft();
  });

  function getAlternateFaceLabel(faceKind) {
    const cleanFaceKind = String(faceKind || "single")
      .trim()
      .toLowerCase();

    if (cleanFaceKind === "front") {
      return "Front";
    }

    if (cleanFaceKind === "back") {
      return "Back";
    }

    return "";
  }

  function getAlternateBleedLabel(source) {
    if (!source || !source.remove_bleed) {
      return "";
    }

    let label = "Full Bleed";

    if (
      source.bleed_size_mm !== null &&
      source.bleed_size_mm !== undefined &&
      String(source.bleed_size_mm).trim() !== ""
    ) {
      const bleedSize = String(source.bleed_size_mm)
        .replace(/\.0+$/, "")
        .trim();

      if (bleedSize) {
        label += " " + bleedSize + "mm";
      }
    }

    return label;
  }

  function getAlternateSourceMeta(source) {
    const parts = [];
    const faceLabel = getAlternateFaceLabel(
      source ? source.face_kind : "single",
    );

    const bleedLabel = getAlternateBleedLabel(source);

    if (faceLabel) {
      parts.push(faceLabel);
    }

    if (bleedLabel) {
      parts.push(bleedLabel);
    }

    return parts.join(" • ") || "Alternate Image";
  }

  function renderActiveAlternateSources(sources, card) {
    if (!alternateActiveSource) {
      return;
    }

    const activeSources = (sources || []).filter(function (source) {
      return Boolean(source.is_enabled);
    });

    alternateActiveSource.innerHTML = "";

    if (!activeSources.length) {
      const emptyTitle = document.createElement("div");

      emptyTitle.className = "alternate-active-source-title";

      emptyTitle.textContent = editingFace === "back" && !card?.is_dual_faced ? "Not assigned" :
        card?.custom_card ? "Custom Card / Original Image" : "Scryfall / Default Image";

      alternateActiveSource.appendChild(emptyTitle);

      if (card?.custom_card && editingFace === "front") {
        const meta = document.createElement("div");
        meta.className = "alternate-active-source-meta";
        meta.textContent = [
          card.custom_card.creator ? "Creator: " + card.custom_card.creator : "",
          card.custom_card.artist ? "Artist: " + card.custom_card.artist : "",
        ].filter(Boolean).join(" • ");
        alternateActiveSource.appendChild(meta);
      }

      return;
    }

    activeSources.forEach(function (source) {
      const item = document.createElement("div");
      item.className = "alternate-active-source-item";

      const title = document.createElement("div");
      title.className = "alternate-active-source-title";

      title.textContent = getAlternateFaceTitle(source.face_kind, card);

      const meta = document.createElement("div");
      meta.className = "alternate-active-source-meta";
      meta.textContent = getAlternateSourceMeta(source);

      item.appendChild(title);
      item.appendChild(meta);

      alternateActiveSource.appendChild(item);
    });
  }

  function getRememberedAlternateRemoveBleed() {
    try {
      return (
        window.localStorage.getItem(alternateRemoveBleedPreferenceKey) === "1"
      );
    } catch (error) {
      return false;
    }
  }

  function rememberAlternateRemoveBleed(isEnabled) {
    try {
      window.localStorage.setItem(
        alternateRemoveBleedPreferenceKey,
        isEnabled ? "1" : "0",
      );
    } catch (error) {
      // Browser storage may be unavailable or blocked.
    }
  }

  function applyRememberedAlternateRemoveBleed() {
    if (alternateRemoveBleedInput) {
      alternateRemoveBleedInput.checked = getRememberedAlternateRemoveBleed();
    }
  }

  function releaseAlternatePreviewObjectUrl() {
    if (!currentAlternatePreviewObjectUrl) {
      return;
    }

    URL.revokeObjectURL(currentAlternatePreviewObjectUrl);

    currentAlternatePreviewObjectUrl = "";
  }

  function showAlternatePreviewPlaceholder(message, caption) {
    if (alternatePreviewImage) {
      alternatePreviewImage.classList.add("hidden");
      alternatePreviewImage.removeAttribute("src");
      alternatePreviewImage.alt = "";
    }

    if (alternatePreviewEmpty) {
      alternatePreviewEmpty.textContent = message || "No preview available.";

      alternatePreviewEmpty.classList.remove("hidden");
    }

    if (alternatePreviewCaption) {
      alternatePreviewCaption.textContent = caption || "";
    }
  }

  function showAlternatePreviewImage(rawUrl, caption) {
    const cleanUrl = String(rawUrl || "").trim();

    if (!cleanUrl) {
      showAlternatePreviewPlaceholder("No preview available.", caption || "");

      return;
    }

    if (alternatePreviewEmpty) {
      alternatePreviewEmpty.classList.add("hidden");
    }

    if (alternatePreviewImage) {
      alternatePreviewImage.alt = currentAlternateCardName
        ? currentAlternateCardName + " image preview"
        : "Alternate image preview";

      alternatePreviewImage.src = cleanUrl;
      alternatePreviewImage.classList.remove("hidden");
    }

    if (alternatePreviewCaption) {
      alternatePreviewCaption.textContent = caption || "Image preview";
    }
  }

  function getCurrentAlternatePreviewUrl() {
    const cleanUrl = String(currentImagePreviewUrl || "").trim();

    if (!cleanUrl) {
      return "";
    }

    const scopedUrl = window.iMomirImageUrl(cleanUrl);
    const previewUrl = new URL(scopedUrl, window.location.href);

    const faceKind = alternateFaceKind
      ? String(alternateFaceKind.value || "")
          .trim()
          .toLowerCase()
      : "";

    if (faceKind === "front" || faceKind === "back") {
      previewUrl.searchParams.set("face", faceKind);
    }

    previewUrl.searchParams.set(
      "v",
      currentImagePreviewVersion || String(Date.now()),
    );

    return previewUrl.toString();
  }

  function updateAlternateImagePreview() {
    const sourceType = alternateSourceType
      ? alternateSourceType.value
      : "uploaded_file";

    if (alternateAddButton) {
      alternateAddButton.disabled = sourceType === "uploaded_file"
        ? !alternateFileInput?.files?.length
        : !String(sourceType === "external_url" ? alternateExternalUrlInput?.value : alternateLocalPathInput?.value).trim();
    }

    if (sourceType === "uploaded_file") {
      const selectedFile =
        alternateFileInput &&
        alternateFileInput.files &&
        alternateFileInput.files.length
          ? alternateFileInput.files[0]
          : null;

      if (selectedFile) {
        releaseAlternatePreviewObjectUrl();

        currentAlternatePreviewObjectUrl = URL.createObjectURL(selectedFile);

        showAlternatePreviewImage(
          currentAlternatePreviewObjectUrl,
          selectedFile.name || "Selected upload",
        );

        return;
      }
    }

    if (sourceType === "external_url") {
      const externalUrl = String(
        alternateExternalUrlInput ? alternateExternalUrlInput.value : "",
      ).trim();

      if (externalUrl) {
        releaseAlternatePreviewObjectUrl();

        showAlternatePreviewImage(externalUrl, "External URL preview");

        return;
      }
    }

    releaseAlternatePreviewObjectUrl();

    if (editingFace === "back" && !currentAlternatePayload?.card?.is_dual_faced && !selectedActiveSource()) {
      showAlternatePreviewPlaceholder("Add a back image. Your front stays unchanged.", "Choose an image for this side.");
      return;
    }

    const currentPreviewUrl = getCurrentAlternatePreviewUrl();

    if (currentPreviewUrl) {
      showAlternatePreviewImage(
        currentPreviewUrl,
        sourceType === "local_file"
          ? "Current image — local file preview updates after saving"
          : "Current active image",
      );

      return;
    }

    showAlternatePreviewPlaceholder("Loading current image...", "");
  }

  function scheduleAlternateExternalPreview() {
    if (alternateExternalPreviewTimer !== null) {
      window.clearTimeout(alternateExternalPreviewTimer);
    }

    alternateExternalPreviewTimer = window.setTimeout(function () {
      alternateExternalPreviewTimer = null;
      updateAlternateImagePreview();
    }, 250);
  }

  function refreshAlternateImageHelpTargets() {
    if (
      window.DeckadenceHelp &&
      typeof window.DeckadenceHelp.refreshContextTargets === "function"
    ) {
      window.DeckadenceHelp.refreshContextTargets();
    }
  }

  function configureAlternateImageFaceKindOptions(card) {
    const isDualFaced = hasTwoFaces();

    const frontFaceName =
      card && card.front_face_name ? String(card.front_face_name) : "Front";

    const backFaceName =
      card && card.back_face_name ? String(card.back_face_name) : "Back";

    if (alternateFaceKindRow) {
      alternateFaceKindRow.classList.toggle(
        "alternate-image-field-hidden",
        true,
      );
    }

    if (alternateFaceKindSingleOption) {
      alternateFaceKindSingleOption.textContent = "Single";

      alternateFaceKindSingleOption.disabled = Boolean(card.is_dual_faced);

      alternateFaceKindSingleOption.hidden = Boolean(card.is_dual_faced);
    }

    if (alternateFaceKindFrontOption) {
      alternateFaceKindFrontOption.textContent = "Front - " + frontFaceName;

      alternateFaceKindFrontOption.disabled = !card.is_dual_faced;

      alternateFaceKindFrontOption.hidden = !card.is_dual_faced;
    }

    if (alternateFaceKindBackOption) {
      alternateFaceKindBackOption.textContent = "Back - " + backFaceName;

      alternateFaceKindBackOption.disabled = !isDualFaced;

      alternateFaceKindBackOption.hidden = !isDualFaced;
    }

    if (alternateFaceKind) {
      alternateFaceKind.value = editingFace === "back" ? "back" : card.is_dual_faced ? "front" : "single";
    }

    document.getElementById("alternateImageSides").classList.remove("hidden");
    document.getElementById("alternateImageSidesTitle").textContent = card.is_dual_faced ? "Double-sided card" : isDualFaced ? "Custom double-sided" : "Standard card back";
    document.getElementById("alternateImageSidesCaption").textContent = card.is_dual_faced ? "Manage the artwork for each printed face." : isDualFaced ? "Front and back are images of the same card." : "Add different artwork or a translation to the reverse.";
    addBackButton.classList.toggle("hidden", isDualFaced);
    standardBackButton.classList.toggle("hidden", !isDualFaced || Boolean(card.is_dual_faced));
    document.getElementById("alternateImageCustomBackBadge").classList.toggle("hidden", !isDualFaced || Boolean(card.is_dual_faced));
    faceTabs.classList.toggle("hidden", !isDualFaced);
    document.getElementById("alternateImageFacePair").classList.toggle("hidden", !isDualFaced);
    document.getElementById("alternateImageSidesNote").classList.toggle("hidden", !isDualFaced);
    alternateOverlay.querySelectorAll("[data-alternate-face]").forEach(button => {
      button.setAttribute(button.getAttribute("role") === "tab" ? "aria-selected" : "aria-pressed", String(button.dataset.alternateFace === editingFace));
    });
    document.getElementById("alternateImageFacePanel").setAttribute("aria-labelledby", editingFace === "front" ? "alternateImageFrontTab" : "alternateImageBackTab");
    const label = editingFace === "back" ? "Back" : "Front";
    document.getElementById("alternateImagePreviewHeading").textContent = label + " Preview";
    document.getElementById("alternateImageActiveHeading").textContent = "Active Source" + (isDualFaced ? " · " + label : "");
    document.getElementById("alternateImageSourcesHeading").textContent = "Alternate Sources" + (isDualFaced ? " · " + label : "");
    const backReady = Boolean(card.is_dual_faced || currentAlternatePayload.active_sources?.back);
    document.getElementById("alternateImageFrontTabCaption").textContent = card.front_face_name || "Current artwork";
    document.getElementById("alternateImageBackTabCaption").textContent = backReady ? (card.back_face_name || "Custom artwork") : "Image needed";
    document.getElementById("alternateImageBackSummary").textContent = backReady ? (card.back_face_name || "Custom artwork") : "Image needed";
    for (const face of ["front", "back"]) {
      const image = document.getElementById(face === "front" ? "alternateImageFrontThumb" : "alternateImageBackThumb");
      image.classList.toggle("hidden", face === "back" && !backReady);
      if (face === "front" || backReady) {
        const url = new URL(window.iMomirImageUrl(currentImagePreviewUrl), window.location.href);
        url.searchParams.set("face", face);
        url.searchParams.set("v", currentImagePreviewVersion);
        image.src = url.toString();
      } else image.removeAttribute("src");
    }
    document.getElementById("alternateImageBackThumbEmpty").classList.toggle("hidden", backReady);
  }

  function updateAlternateSourceFieldVisibility() {
    const sourceType = alternateSourceType
      ? alternateSourceType.value
      : "uploaded_file";

    alternateExternalUrlFields.forEach(function (field) {
      field.classList.toggle(
        "alternate-image-field-hidden",
        sourceType !== "external_url",
      );
    });

    alternateUploadFileFields.forEach(function (field) {
      field.classList.toggle(
        "alternate-image-field-hidden",
        sourceType !== "uploaded_file",
      );
    });

    alternateLocalFileFields.forEach(function (field) {
      field.classList.toggle(
        "alternate-image-field-hidden",
        sourceType !== "local_file",
      );
    });
  }

  function applyDefaultAlternateSourceNameIfBlank() {
    if (!alternateSourceNameInput || alternateSourceNameInput.value.trim()) {
      return;
    }

    const sourceType = alternateSourceType
      ? alternateSourceType.value
      : "uploaded_file";

    if (sourceType === "uploaded_file") {
      alternateSourceNameInput.value = "Upload File";
      return;
    }

    if (sourceType === "external_url") {
      const domainName = getDomainFromUrl(
        alternateExternalUrlInput ? alternateExternalUrlInput.value : "",
      );
      alternateSourceNameInput.value = domainName || "External URL";
      return;
    }

    if (sourceType === "local_file") {
      alternateSourceNameInput.value = "Local File";
    }
  }

  function setAlternateInputLocked(isLocked) {
    [
      alternateSourceType,
      alternateSourceNameInput,
      alternateFaceKind,
      alternateExternalUrlInput,
      alternateFileInput,
      alternateLocalPathInput,
      alternateNotesInput,
      alternateRemoveBleedInput,
    ].forEach(function (field) {
      if (field) {
        field.disabled = isLocked;
        field.readOnly = isLocked;
      }
    });

    if (alternateAddButton) {
      alternateAddButton.classList.toggle("hidden", isLocked);
    }

    if (alternateSaveFrameButton) {
      alternateSaveFrameButton.classList.toggle("hidden", !isLocked);
    }

    if (alternateFoilInput) {
      alternateFoilInput.disabled = !currentFoilUpdateUrl;
      alternateFoilInput.readOnly = false;
    }
  }

  function populateFrameTemplateOptions(options, selectedValue) {
    if (!alternateExportFrameTemplate) {
      return;
    }

    alternateExportFrameTemplate.innerHTML = "";

    (options || []).forEach(function (option) {
      const optionElement = document.createElement("option");
      optionElement.value = option.value || "auto";
      optionElement.textContent = option.label || option.value || "Automatic";
      alternateExportFrameTemplate.appendChild(optionElement);
    });

    alternateExportFrameTemplate.value = selectedValue || "auto";
  }

  function showAlternateMessage(message, isError) {
    if (!alternateMessage) {
      return;
    }

    alternateMessage.textContent = message || "";
    alternateMessage.classList.toggle("hidden", !message);
    alternateMessage.style.background = isError ? "#4b1f1f" : "";
  }

  function getAlternateStateFromPayload(payload) {
    const sources =
      payload && Array.isArray(payload.alternate_sources)
        ? payload.alternate_sources
        : [];

    const enabledSources = sources.filter(function (source) {
      return Boolean(source.is_enabled);
    });

    return {
      hasAlternateSource: enabledSources.length > 0,
      removeBleed: enabledSources.some(function (source) {
        return Boolean(source.remove_bleed);
      }),
    };
  }

  function refreshCardImages(cardUuid, alternateState, imageUrl) {
    if (!cardUuid) return;
    window.iMomirCardFlip?.invalidateCard?.(cardUuid);
    const url = new URL(
      imageUrl || currentImagePreviewUrl ||
        "/chaos-card-image/" + encodeURIComponent(cardUuid),
      window.location.href,
    );
    url.searchParams.set("v", String(Date.now()));
    url.searchParams.set("face", "front");
    const cacheBustedUrl = url.toString();
    document
      .querySelectorAll('[data-card-uuid="' + CSS.escape(cardUuid) + '"] img')
      .forEach(function (imageElement) {
        if (window.iMomirCardFlip)
          window.iMomirCardFlip.resetImageBinding(imageElement);
        imageElement.src = cacheBustedUrl;
        if (imageElement.hasAttribute("data-card-image-src"))
          imageElement.dataset.cardImageSrc = cacheBustedUrl;
        if (imageElement.hasAttribute("data-zoom-src"))
          imageElement.dataset.zoomSrc = cacheBustedUrl;
      });
    document.dispatchEvent(
      new CustomEvent("imomir:card-image-refreshed", {
        detail: {
          cardUuid: cardUuid,
          imageUrl: cacheBustedUrl,
          hasAlternateSource: alternateState
            ? Boolean(alternateState.hasAlternateSource)
            : null,
          removeBleed: alternateState
            ? Boolean(alternateState.removeBleed)
            : null,
        },
      }),
    );
    if (window.iMomirCardFlip) window.iMomirCardFlip.enhance(document);
  }

  function refreshTrackedCardImages(cardUuid, reason, alternateState) {
    if (!cardUuid) {
      return;
    }

    const signature = [
      cardUuid,
      reason || "card-image",
      alternateState ? String(Boolean(alternateState.hasAlternateSource)) : "",
      alternateState ? String(Boolean(alternateState.removeBleed)) : "",
      Date.now(),
    ].join("|");

    if (
      window.iMomirRefresh &&
      typeof window.iMomirRefresh.changed === "function"
    ) {
      window.iMomirRefresh.changed(
        "chaos-card-image:" + cardUuid,
        signature,
        function () {
          refreshCardImages(cardUuid, alternateState);
        },
      );
      return;
    }

    refreshCardImages(cardUuid, alternateState);
  }

  function setAlternateFoilContext(options) {
    const contextOptions = options || {};

    currentFoilUpdateUrl = contextOptions.foilUpdateUrl || "";

    if (alternateFoilRow) {
      alternateFoilRow.classList.toggle("hidden", !currentFoilUpdateUrl);
    }

    if (alternateFoilInput) {
      alternateFoilInput.checked = String(contextOptions.isFoil || "0") === "1";
      alternateFoilInput.disabled = !currentFoilUpdateUrl;
    }
  }

  async function saveAlternateFoilState() {
    if (!alternateFoilInput || !currentFoilUpdateUrl) {
      return;
    }

    const requestedFoilState = alternateFoilInput.checked;

    alternateFoilInput.disabled = true;

    try {
      const response = await fetch(currentFoilUpdateUrl, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          is_foil: requestedFoilState,
        }),
      });

      const payload = await response.json();

      if (!response.ok || !payload.ok) {
        throw new Error(payload.message || "Could not update foil status.");
      }

      document.dispatchEvent(
        new CustomEvent("imomir:card-image-refreshed", {
          detail: {
            cardUuid: currentAlternateCardUuid,
            imageUrl: "",
            hasAlternateSource: null,
            removeBleed: null,
            isFoil: requestedFoilState,
            foilUpdateUrl: currentFoilUpdateUrl,
          },
        }),
      );

      showAlternateMessage(payload.message || "Foil status updated.", false);
    } catch (error) {
      alternateFoilInput.checked = !requestedFoilState;
      showAlternateMessage(error.message || String(error), true);
    } finally {
      alternateFoilInput.disabled = false;
    }
  }

  function openAlternateModal(cardUuid, cardName, options) {
    if (alternateMutationPending || cardPickerOverlay) return;
    alternateModalVersion += 1;
    currentImageScopeToken = null;
    currentAlternatePayload = null;
    replacingCustomImage = false;
    editingFace = "front";
    browseCardsButton?.classList.add("hidden");
    customBackDraft = false;
    faceDrafts = {};
    for (const id of ["alternateImageSides", "alternateImageFaceTabs", "alternateImageFacePair", "alternateImageCustomBackBadge"]) document.getElementById(id)?.classList.add("hidden");
    alternateReplaceButton?.classList.add("hidden");
    alternateCancelReplaceButton?.classList.add("hidden");
    alternateDeleteCustomRow?.classList.add("hidden");
    currentImagePreviewUrl = "";
    currentImagePreviewVersion = "";
    currentAlternateCardUuid = cardUuid || "";

    if (alternateIsolationBadge) {
      alternateIsolationBadge.classList.add("hidden");
    }

    showAlternatePreviewPlaceholder("Loading current image...", "");
    currentAlternateCardName = cardName || currentAlternateCardUuid;

    if (!currentAlternateCardUuid || !alternateOverlay) {
      return;
    }

    if (alternateCardUuidInput) {
      alternateCardUuidInput.value = currentAlternateCardUuid;
    }

    if (alternateCardName) {
      alternateCardName.textContent = currentAlternateCardName;
    }

    if (alternateForm) {
      alternateForm.reset();
      applyRememberedAlternateRemoveBleed();
    }

    if (alternateSourceType) {
      alternateSourceType.value = "uploaded_file";
    }

    if (alternateSourceNameInput) {
      alternateSourceNameInput.value = "";
    }

    showAlternateMessage("", false);
    currentActiveAlternateSourceId = null;
    setAlternateFoilContext(options);
    setAlternateInputLocked(false);

    if (alternateSourceComposer) {
      alternateSourceComposer.classList.remove("hidden");
    }

    updateAlternateSourceFieldVisibility();
    updateAlternateImagePreview();

    alternateOverlay.classList.remove("hidden");
    alternateOverlay.setAttribute("aria-hidden", "false");

    loadAlternateSources();
  }

  function closeAlternateModal() {
    if (alternateMutationPending || cardPickerOverlay) return;
    alternateModalVersion += 1;
    currentImageScopeToken = null;
    if (!alternateOverlay) {
      return;
    }

    alternateOverlay.classList.add("hidden");
    alternateOverlay.setAttribute("aria-hidden", "true");

    if (alternateExternalPreviewTimer !== null) {
      window.clearTimeout(alternateExternalPreviewTimer);

      alternateExternalPreviewTimer = null;
    }

    releaseAlternatePreviewObjectUrl();

    currentAlternateCardUuid = "";
    currentAlternateCardName = "";
    currentFoilUpdateUrl = "";
  }

  function renderAlternateSources(payload) {
    currentAlternatePayload = payload;
    replacingCustomImage = false;
    currentImageScopeToken = payload.image_scope.token;
    currentImagePreviewUrl = payload.image_url;
    currentImagePreviewVersion = String(Date.now());

    if (alternateIsolationBadge) {
      alternateIsolationBadge.classList.toggle(
        "hidden",
        !Boolean(payload.image_scope.is_isolated),
      );
    }

    const sources = (payload.alternate_sources || []).filter(source =>
      (source.face_kind === "back") === (editingFace === "back"));
    const activeSource = selectedActiveSource();
    const card = payload.card || {};
    const isCustomCard = Boolean(card.custom_card);
    const isCustomFront = isCustomCard && editingFace === "front";
    browseCardsButton?.classList.toggle("hidden", editingFace !== "back");
    alternateDeleteCustomRow?.classList.toggle("hidden", !isCustomCard);
    alternateOverlay.classList.toggle("alternate-image-custom-editor", isCustomCard);
    const isDualFaced = hasTwoFaces();

    configureAlternateImageFaceKindOptions(card);

    currentActiveAlternateSourceId = activeSource
      ? activeSource.alternate_source_id
      : null;

    populateFrameTemplateOptions(
      payload.frame_template_options || [],
      activeSource ? activeSource.export_frame_template || "auto" : "auto",
    );

    const hideSourceComposer = isCustomFront || (sources.length > 0 && !isDualFaced);

    if (alternateSourceComposer) {
      alternateSourceComposer.classList.toggle("hidden", hideSourceComposer);
    }

    setAlternateInputLocked(isCustomFront || (Boolean(activeSource) && !isDualFaced));
    if (alternateRemoveBleedInput && activeSource) {
      alternateRemoveBleedInput.checked = Boolean(activeSource.remove_bleed);
      alternateRemoveBleedInput.disabled = !isCustomCard && !isDualFaced;
      alternateRemoveBleedInput.readOnly = false;
    } else if (alternateRemoveBleedInput) {
      alternateRemoveBleedInput.checked = false;
    }
    if (alternateSaveFrameButton) {
      alternateSaveFrameButton.textContent = isCustomFront ? "Save Changes" : "Update";
      alternateSaveFrameButton.classList.toggle("secondary-button", !isCustomFront);
    }
    if (alternateAddButton) {
      alternateAddButton.textContent = editingFace === "back" ? "Add Back Image" : isCustomFront ? "Save Image" : "Add Alternate Source";
    }
    alternateReplaceButton?.classList.toggle("hidden", !isCustomFront);
    alternateCancelReplaceButton?.classList.add("hidden");

    if (alternateAddButton && hideSourceComposer) {
      alternateAddButton.classList.add("hidden");
    }

    renderActiveAlternateSources(activeSource ? [activeSource] : [], card);

    updateAlternateImagePreview();

    if (!alternateSourceList) {
      return;
    }

    alternateSourceList.innerHTML = "";

    if (!sources.length) {
      const emptyRow = document.createElement("div");
      emptyRow.className = "alternate-source-empty";

      const emptyTitle = document.createElement("strong");
      emptyTitle.textContent = editingFace === "back" ? "No back sources yet" : "No alternate sources yet";

      const emptyText = document.createElement("span");
      emptyText.textContent =
        editingFace === "back" && !card.is_dual_faced
          ? "Upload an image, enter a URL, or browse cards or MPCFill."
          : payload.card?.custom_card
          ? "Deckadence is currently using the original custom card artwork or its upscaled image."
          : "Deckadence is currently using a Scryfall base or upscaled image.";

      emptyRow.appendChild(emptyTitle);
      emptyRow.appendChild(emptyText);

      alternateSourceList.appendChild(emptyRow);
      refreshAlternateImageHelpTargets();
      return;
    }

    sources.forEach(function (source) {
      const row = document.createElement("div");

      row.className = "metadata-row alternate-source-row";

      row.dataset.helpId = "alternate-image-source-entry";

      const copy = document.createElement("div");
      copy.className = "alternate-source-copy";

      const title = document.createElement("div");
      title.className = "alternate-source-title";

      title.textContent = source.is_custom_original
        ? "Original custom image"
        : getAlternateFaceTitle(source.face_kind, payload.card || {});

      const meta = document.createElement("div");
      meta.className = "alternate-source-meta";
      meta.textContent = getAlternateSourceMeta(source);

      copy.appendChild(title);
      copy.appendChild(meta);

      const actions = document.createElement("div");
      actions.className = "alternate-source-actions";

      const enabledButton = document.createElement("button");

      enabledButton.type = "button";
      enabledButton.className = "alternate-source-action-button";

      enabledButton.dataset.helpId = "alternate-image-source-toggle";

      const enabledIcon = document.createElement("i");

      enabledIcon.className = source.is_enabled
        ? "fa-solid fa-eye-slash"
        : "fa-solid fa-eye";

      enabledIcon.setAttribute("aria-hidden", "true");

      const enabledLabel = document.createElement("span");

      enabledLabel.textContent = source.is_enabled ? "Disable" : "Enable";

      enabledButton.appendChild(enabledIcon);
      enabledButton.appendChild(enabledLabel);

      enabledButton.addEventListener("click", function () {
        toggleAlternateSource(source.alternate_source_id, !source.is_enabled);
      });

      const deleteButton = document.createElement("button");

      deleteButton.type = "button";

      deleteButton.className =
        "alternate-source-action-button " + "alternate-source-delete-button";

      deleteButton.dataset.helpId = "alternate-image-source-delete";

      const deleteIcon = document.createElement("i");

      deleteIcon.className = "fa-solid fa-trash";

      deleteIcon.setAttribute("aria-hidden", "true");

      const deleteLabel = document.createElement("span");

      deleteLabel.textContent = "Delete";

      deleteButton.appendChild(deleteIcon);
      deleteButton.appendChild(deleteLabel);

      deleteButton.addEventListener("click", function () {
        deleteAlternateSource(source.alternate_source_id);
      });

      if (!source.is_custom_original) {
        actions.appendChild(enabledButton);
        actions.appendChild(deleteButton);
      }

      row.appendChild(copy);
      row.appendChild(actions);

      alternateSourceList.appendChild(row);
    });

    refreshAlternateImageHelpTargets();
  }

  async function loadAlternateSources() {
    if (!currentAlternateCardUuid) return null;
    const cardUuid = currentAlternateCardUuid;
    const version = alternateModalVersion;
    currentImageScopeToken = null;
    if (alternateActiveSource) alternateActiveSource.textContent = "Loading...";
    if (alternateSourceList) alternateSourceList.innerHTML = "";
    try {
      const response = await fetch(
        alternateRequestUrl(
          "/chaos/cards/" + encodeURIComponent(cardUuid) + "/alternate-sources",
        ),
        { headers: { Accept: "application/json" }, cache: "no-store" },
      );
      const payload = await response.json();
      if (
        version !== alternateModalVersion ||
        cardUuid !== currentAlternateCardUuid
      )
        return null;
      if (!response.ok || !payload.ok)
        throw new Error(payload.message || "Could not load alternate sources.");
      renderAlternateSources(payload);
      updateAlternateIndicators(
        cardUuid,
        getAlternateStateFromPayload(payload),
      );
      return payload;
    } catch (error) {
      if (version === alternateModalVersion)
        showAlternateMessage(error.message || String(error), true);
      return null;
    }
  }

  async function toggleAlternateSource(alternateSourceId, enabled) {
    await saveAlternateChange(
      "/chaos/alternate-sources/" + alternateSourceId + "/toggle",
      {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: enabled }),
      },
    );
  }

  async function deleteAlternateSource(alternateSourceId) {
    if (alternateMutationPending) return;
    const version = alternateModalVersion;
    const confirmed =
      window.iMomirConfirm && typeof window.iMomirConfirm.show === "function"
        ? await window.iMomirConfirm.show({
            title: "Delete Alternate Source",
            message:
              "Delete this source from the image library shown above? This cannot be undone.",
            confirmText: "Delete Source",
            cancelText: "Cancel",
            danger: true,
          })
        : window.confirm(
            "Delete this source from the image library shown above?",
          );
    if (!confirmed || version !== alternateModalVersion) return;
    await saveAlternateChange(
      "/chaos/alternate-sources/" + alternateSourceId + "/delete",
      {},
    );
  }

  async function saveAlternateFrameTemplate() {
    if (currentAlternatePayload?.card?.custom_card && editingFace === "front") {
      const active = selectedActiveSource();
      const payload = await saveAlternateChange(
        "/chaos/cards/" + encodeURIComponent(currentAlternateCardUuid) + "/alternate-sources/settings",
        {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_source_id: active?.alternate_source_id ?? null,
            expected_source_version: active?.updated_at_utc,
            remove_bleed: Boolean(alternateRemoveBleedInput?.checked),
            export_frame_template: alternateExportFrameTemplate?.value || "auto",
          }),
        },
      );
      if (payload && !hasTwoFaces()) closeAlternateModal();
      return;
    }
    if (!currentActiveAlternateSourceId || !alternateExportFrameTemplate)
      return;
    const payload = await saveAlternateChange(
      "/chaos/alternate-sources/" +
        currentActiveAlternateSourceId +
        "/frame-template",
      {
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          export_frame_template: alternateExportFrameTemplate.value || "auto",
        }),
      },
    );
    if (payload && !hasTwoFaces()) closeAlternateModal();
  }

  if (alternateFoilInput) {
    alternateFoilInput.addEventListener("change", saveAlternateFoilState);
  }

  if (alternateSaveFrameButton) {
    alternateSaveFrameButton.addEventListener(
      "click",
      saveAlternateFrameTemplate,
    );
  }

  alternateReplaceButton?.addEventListener("click", function () {
    if (alternateMutationPending || !currentAlternatePayload?.card?.custom_card || editingFace !== "front") return;
    replacingCustomImage = true;
    alternateSourceComposer?.classList.remove("hidden");
    setAlternateInputLocked(false);
    alternateReplaceButton.classList.add("hidden");
    alternateCancelReplaceButton?.classList.remove("hidden");
    alternateFileInput?.focus();
  });

  alternateCancelReplaceButton?.addEventListener("click", function () {
    if (alternateMutationPending || !currentAlternatePayload) return;
    const isFoil = alternateFoilInput?.checked;
    alternateForm.reset();
    if (alternateFoilInput) alternateFoilInput.checked = isFoil;
    updateAlternateSourceFieldVisibility();
    renderAlternateSources(currentAlternatePayload);
  });

  let customCardChanges = null;
  try {
    if (typeof BroadcastChannel === "function") {
      customCardChanges = new BroadcastChannel("deckadence-custom-cards");
    }
  } catch (_) {
    // Embedded browsers may expose the API without allowing channels.
  }

  function notifyCustomCardDeleted(cardUuid) {
    const packCards = document.querySelectorAll('.chaos-pack-view-card[data-card-uuid="' + CSS.escape(cardUuid) + '"]');
    packCards.forEach(card => card.remove());
    if (packCards.length) {
      document.querySelectorAll('[data-pack-card-count]').forEach(count => {
        count.textContent = String(document.querySelectorAll('.chaos-pack-view-card').length);
      });
    }
    document.dispatchEvent(new CustomEvent("deckadence:custom-card-deleted", {
      detail: { cardUuid },
    }));
  }

  function receiveCustomCardDeletion(cardUuid) {
    if (typeof cardUuid !== "string" || !cardUuid.startsWith("custom-")) return;
    notifyCustomCardDeleted(cardUuid);
    if (cardUuid === currentAlternateCardUuid && !alternateMutationPending) {
      closeAlternateModal();
    }
  }

  if (customCardChanges) customCardChanges.onmessage = event => receiveCustomCardDeletion(event.data?.cardUuid);
  window.addEventListener("storage", function (event) {
    if (event.key !== "deckadence.customCardDeleted" || !event.newValue) return;
    try { receiveCustomCardDeletion(JSON.parse(event.newValue).cardUuid); } catch (_) {}
  });

  function updateCustomCardDeleteState() {
    customCardDeleteConfirm.disabled = customCardDeleteInProgress ||
      customCardDeleteInput.value.trim().toUpperCase() !== "DELETE";
    customCardDeleteConfirm.textContent = customCardDeleteInProgress ? "Deleting..." : "Delete Custom Card";
    customCardDeleteInput.disabled = customCardDeleteInProgress;
    customCardDeleteCancel.disabled = customCardDeleteInProgress;
    customCardDeleteClose.disabled = customCardDeleteInProgress;
    customCardDeleteModal.setAttribute("aria-busy", String(customCardDeleteInProgress));
  }

  function closeCustomCardDeleteModal() {
    if (customCardDeleteInProgress) return;
    customCardDeleteModal.classList.add("hidden");
    customCardDeleteModal.setAttribute("aria-hidden", "true");
    customCardDeleteInput.value = "";
    alternateOverlay.inert = false;
    alternateMutationPending = false;
    alternateDeleteCustomButton.disabled = false;
    alternateDeleteCustomButton.focus();
  }

  alternateDeleteCustomButton?.addEventListener("click", function () {
    if (alternateMutationPending || !currentAlternatePayload?.card?.custom_card) return;
    alternateMutationPending = true;
    alternateDeleteCustomButton.disabled = true;
    alternateOverlay.inert = true;
    document.getElementById("customCardDeleteName").textContent = currentAlternateCardName;
    customCardDeleteInput.value = "";
    customCardDeleteError.textContent = "";
    customCardDeleteError.classList.add("hidden");
    updateCustomCardDeleteState();
    customCardDeleteModal.classList.remove("hidden");
    customCardDeleteModal.setAttribute("aria-hidden", "false");
    customCardDeleteInput.focus();
  });

  customCardDeleteCancel?.addEventListener("click", closeCustomCardDeleteModal);
  customCardDeleteClose?.addEventListener("click", closeCustomCardDeleteModal);
  document.getElementById("customCardDeleteBackdrop")?.addEventListener("click", closeCustomCardDeleteModal);
  customCardDeleteInput?.addEventListener("input", updateCustomCardDeleteState);
  customCardDeleteInput?.addEventListener("keydown", function (event) {
    if (event.key === "Enter") {
      event.preventDefault();
      if (!event.isComposing) customCardDeleteConfirm.click();
    }
  });
  document.addEventListener("keydown", function (event) {
    if (!customCardDeleteModal || customCardDeleteModal.classList.contains("hidden")) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      closeCustomCardDeleteModal();
    } else if (event.key === "Tab") {
      const controls = Array.from(customCardDeleteModal.querySelectorAll("button:not(:disabled), input:not(:disabled)"));
      const index = controls.indexOf(document.activeElement);
      if (!controls.length || index < 0 || (event.shiftKey ? index === 0 : index === controls.length - 1)) {
        event.preventDefault();
        controls[event.shiftKey ? controls.length - 1 : 0]?.focus();
      }
    }
  }, true);

  customCardDeleteConfirm?.addEventListener("click", async function () {
    const confirmation = customCardDeleteInput.value.trim().toUpperCase();
    if (customCardDeleteInProgress || confirmation !== "DELETE" ||
        customCardDeleteModal.classList.contains("hidden") || !currentAlternatePayload?.card?.custom_card) return;
    const cardUuid = currentAlternateCardUuid;
    let deleted = false;
    customCardDeleteInProgress = true;
    updateCustomCardDeleteState();
    customCardDeleteError.classList.add("hidden");
    try {
      const response = await fetch("/custom-cards/" + encodeURIComponent(cardUuid) + "/delete", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({ delete_confirmation: confirmation }),
      });
      const payload = await response.json();
      if (!response.ok || !payload.ok) throw new Error(payload.message || "Could not delete the custom card.");
      deleted = true;
      notifyCustomCardDeleted(cardUuid);
      try {
        if (customCardChanges) customCardChanges.postMessage({ cardUuid });
        else {
          localStorage.setItem("deckadence.customCardDeleted", JSON.stringify({ cardUuid, at: Date.now() }));
          localStorage.removeItem("deckadence.customCardDeleted");
        }
      } catch (_) { /* Other tabs can refresh if messaging/storage is blocked. */ }
      window.iMomirToast?.success("Custom card deleted.");
    } catch (error) {
      customCardDeleteError.textContent = error.message || String(error);
      customCardDeleteError.classList.remove("hidden");
    } finally {
      customCardDeleteInProgress = false;
      updateCustomCardDeleteState();
      if (deleted) {
        closeCustomCardDeleteModal();
        closeAlternateModal();
      } else customCardDeleteInput.focus();
    }
  });

  // Add Cards inserts rows after this script runs. Grid and context-menu
  // controls also forward clicks to those rows, so handle current buttons.
  document.addEventListener("click", function (event) {
    const button = event.target.closest?.(".alternate-image-button");
    if (!button || button.matches(":disabled") || !alternateOverlay) return;
    event.preventDefault();
    openAlternateModal(
      button.getAttribute("data-card-uuid") || "",
      button.getAttribute("data-card-name") || "",
      {
        foilUpdateUrl: button.getAttribute("data-foil-update-url") || "",
        isFoil: button.getAttribute("data-is-foil") || "0",
      },
    );
  });

  window.iMomirAlternateImage = window.iMomirAlternateImage || {};
  window.iMomirAlternateImage.refreshFromPayload = function (cardUuid, payload) {
    const state = getAlternateStateFromPayload(payload);
    updateAlternateIndicators(cardUuid, state);
    refreshCardImages(cardUuid, state, payload.image_url);
  };

  window.iMomirAlternateImage.open = function (cardUuid, cardName, options) {
    openAlternateModal(cardUuid || "", cardName || "", options || {});
  };

  browseCardsButton?.addEventListener("click", function () {
    if (!currentAlternatePayload || alternateMutationPending || cardPickerOverlay || editingFace !== "back") return;
    const version = alternateModalVersion;
    const targetUuid = currentAlternateCardUuid;
    const overlay = document.createElement("div");
    overlay.className = "alternate-image-card-picker";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.setAttribute("aria-label", "Choose Back from Cards");
    const frame = document.createElement("iframe");
    frame.title = "Choose Back from Cards";
    frame.tabIndex = 0;
    const url = new URL("/card-image-picker", location.href);
    url.searchParams.set("q", currentAlternateCardName);
    frame.src = url.href;
    const loading = document.createElement("div");
    loading.className = "alternate-image-card-picker-loading";
    const loadingText = document.createElement("p");
    loadingText.textContent = "Opening card library…";
    loadingText.setAttribute("role", "status");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "action-button secondary-button";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () => window.iMomirAlternateImage.cardPicker?.close(frame.contentWindow));
    loading.append(loadingText, cancel);
    overlay.append(frame, loading);
    cardPickerOverlay = overlay;
    alternateOverlay.inert = true;
    window.iMomirAlternateImage.cardPicker = {
      imageUrl: raw => window.iMomirImageUrl(raw),
      ready: function (source) {
        if (source !== frame.contentWindow) return;
        loading.remove();
        frame.focus();
      },
      close: function (source) {
        if (source !== frame.contentWindow || cardPickerBusy) return;
        overlay.remove();
        cardPickerOverlay = null;
        window.iMomirAlternateImage.cardPicker = null;
        alternateOverlay.inert = false;
        browseCardsButton.focus({preventScroll: true});
      },
      select: async function (source, card, face) {
        if (source !== frame.contentWindow || cardPickerBusy || alternateMutationPending ||
            version !== alternateModalVersion || targetUuid !== currentAlternateCardUuid || editingFace !== "back")
          throw new Error("The card changed. Reopen Browse Cards from the Back screen.");
        cardPickerBusy = true;
        try {
          // Copy the selected artwork so later edits to that card do not change this back.
          const imageUrl = new URL(window.iMomirImageUrl("/chaos-card-image/" + encodeURIComponent(card.card_uuid)), location.href);
          imageUrl.searchParams.set("face", face === "back" ? "back" : "front");
          const response = await fetch(imageUrl);
          if (!response.ok) throw new Error("The selected card image could not be loaded. Try another printing.");
          const blob = await response.blob();
          if (!blob.type.startsWith("image/")) throw new Error("The selected printing did not return an image.");
          if (version !== alternateModalVersion || targetUuid !== currentAlternateCardUuid)
            throw new Error("The card changed. Reopen Browse Cards from the Back screen.");
          const formData = new FormData();
          formData.set("source_type", "uploaded_file");
          formData.set("face_kind", "back");
          formData.set("source_name", "Card Library · " + card.card_name + " · " + card.set_code + " #" + card.collector_number + (face === "back" ? " · Back" : ""));
          const extension = blob.type === "image/png" ? "png" : blob.type === "image/webp" ? "webp" : "jpg";
          formData.set("alternate_image_file", blob, "card-back." + extension);
          formData.set("export_frame_template", alternateExportFrameTemplate?.value || "auto");
          const payload = await saveAlternateChange(
            "/chaos/cards/" + encodeURIComponent(targetUuid) + "/alternate-sources/add",
            { body: formData },
          );
          if (!payload) throw new Error(alternateMessage.textContent || "The back image could not be saved.");
          delete faceDrafts.back;
          restoreFaceDraft();
          if (alternateRemoveBleedInput) alternateRemoveBleedInput.checked = false;
        } finally {
          cardPickerBusy = false;
        }
      },
    };
    document.body.appendChild(overlay);
  });

  const mpcFillButton = document.getElementById("alternateImageMpcFillButton");
  mpcFillButton?.addEventListener("click", function () {
    if (!currentAlternatePayload || alternateMutationPending) {
      showAlternateMessage("Wait for the image library to load before browsing.", false);
      return;
    }
    const version = alternateModalVersion;
    const cardUuid = currentAlternateCardUuid;
    const card = currentAlternatePayload.card || {};
    window.DeckadenceMpcFill?.open({
      cardName: currentAlternateCardName,
      cardType: /token/i.test(card.type_line || card.card_type || "") ? "TOKEN" : "CARD",
      faces: hasTwoFaces() ? [{ value: card.is_dual_faced ? "front" : "single", label: "Front" }, { value: "back", label: "Back" }] : [{ value: "single", label: "Card" }],
      face: alternateFaceKind.value,
      scope: currentAlternatePayload.image_scope.is_isolated ? "This collection only" : "Shared image library",
      parent: alternateOverlay,
      returnFocus: mpcFillButton,
      apply: async function (key, face) {
        if (version !== alternateModalVersion || cardUuid !== currentAlternateCardUuid || alternateMutationPending)
          throw new Error("The card changed. Reopen MPCFill from the image picker.");
        const formData = new FormData();
        selectEditingFace(face === "back" ? "back" : "front");
        formData.set("mpcfill_key", key);
        formData.set("face_kind", face);
        formData.set("export_frame_template", alternateExportFrameTemplate?.value || "auto");
        const payload = await saveAlternateChange(
          "/chaos/cards/" + encodeURIComponent(cardUuid) + "/alternate-sources/add",
          { body: formData },
        );
        if (!payload) throw new Error(alternateMessage.textContent || "The artwork could not be applied.");
        delete faceDrafts[editingFace];
        restoreFaceDraft();
        if (alternateRemoveBleedInput) alternateRemoveBleedInput.checked = true;
        return payload;
      },
    });
  });

  if (alternateBackdrop) {
    alternateBackdrop.addEventListener("click", closeAlternateModal);
  }

  if (alternateCloseButton) {
    alternateCloseButton.addEventListener("click", closeAlternateModal);
  }

  if (alternateForm) {
    alternateForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!currentAlternateCardUuid || alternateMutationPending) return;
      if (currentAlternatePayload?.card?.custom_card && editingFace === "front" && !replacingCustomImage) {
        await saveAlternateFrameTemplate();
        return;
      }
      applyDefaultAlternateSourceNameIfBlank();
      const formData = new FormData(alternateForm);
      if (replacingCustomImage) {
        formData.set("replace_current", "1");
        formData.set("expected_source_id", selectedActiveSource()?.alternate_source_id ?? "");
        formData.set("expected_source_version", selectedActiveSource()?.updated_at_utc || "");
      }
      const payload = await saveAlternateChange(
        "/chaos/cards/" +
          encodeURIComponent(currentAlternateCardUuid) +
          "/alternate-sources/add",
        { body: formData },
      );
      if (!payload) return;
      delete faceDrafts[editingFace];
      const currentFoil = alternateFoilInput?.checked;
      alternateForm.reset();
      if (alternateFoilInput) alternateFoilInput.checked = currentFoil;
      applyRememberedAlternateRemoveBleed();

      if (alternateSourceType) {
        alternateSourceType.value = "uploaded_file";
      }

      if (alternateSourceNameInput) {
        alternateSourceNameInput.value = "";
      }

      updateAlternateSourceFieldVisibility();
      renderAlternateSources(payload);
      updateAlternateImagePreview();

      if (!hasTwoFaces()) {
        closeAlternateModal();
      }
    });
  }

  if (alternateSourceType) {
    alternateSourceType.addEventListener("change", function () {
      updateAlternateSourceFieldVisibility();
      updateAlternateImagePreview();
    });

    updateAlternateSourceFieldVisibility();
  }

  if (alternateFileInput) {
    alternateFileInput.addEventListener("change", updateAlternateImagePreview);
  }

  if (alternateExternalUrlInput) {
    alternateExternalUrlInput.addEventListener(
      "input",
      scheduleAlternateExternalPreview,
    );
  }

  if (alternateLocalPathInput) {
    alternateLocalPathInput.addEventListener(
      "input",
      updateAlternateImagePreview,
    );
  }

  if (alternateFaceKind) {
    alternateFaceKind.addEventListener("change", () => selectEditingFace(alternateFaceKind.value === "back" ? "back" : "front"));
  }

  if (alternatePreviewImage) {
    alternatePreviewImage.addEventListener("load", function () {
      alternatePreviewImage.classList.remove("hidden");

      if (alternatePreviewEmpty) {
        alternatePreviewEmpty.classList.add("hidden");
      }
    });

    alternatePreviewImage.addEventListener("error", function () {
      alternatePreviewImage.classList.add("hidden");

      if (alternatePreviewEmpty) {
        alternatePreviewEmpty.textContent =
          "The selected image could not be previewed.";

        alternatePreviewEmpty.classList.remove("hidden");
      }
    });
  }

  if (alternateRemoveBleedInput) {
    alternateRemoveBleedInput.addEventListener("change", function () {
      rememberAlternateRemoveBleed(alternateRemoveBleedInput.checked);
    });
  }

  document.addEventListener("keydown", function (event) {
    if (
      event.key === "Escape" &&
      !cardPickerOverlay &&
      !window.DeckadenceMpcFill?.isOpen() &&
      alternateOverlay &&
      !alternateOverlay.classList.contains("hidden")
    ) {
      closeAlternateModal();
    }
  });
})();
