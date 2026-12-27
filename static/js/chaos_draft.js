// *** CHAOS DRAFT - Spin and Open Packs ***
document.addEventListener("DOMContentLoaded", function () {
  initializeChaosDraftPage();
});

function initializeChaosDraftPage() {
  const viewButton = document.getElementById("chaosViewButton");
  const openButton = document.getElementById("chaosOpenButton");
  const savePackButton = document.getElementById("chaosSavePackButton");
  const autoSavePackToggle = document.getElementById("chaosAutoSavePackToggle");
  const nextButton = document.getElementById("chaosNextButton");
  const openRow = document.getElementById("chaosDraftOpenRow");
  const spinnerShell = document.getElementById("chaosDraftSpinner");
  const stage = document.getElementById("tvStage");
  const idleCta = document.getElementById("chaosDraftIdleCta");
  const spinCtaButton = document.getElementById("chaosSpinButton");
  const layout = document.getElementById("draftLayoutButton");
  const message = document.getElementById("chaosDraftMessage");
  const chaosDraftScreen = document.getElementById("chaosDraftScreen");

  if (!chaosDraftScreen) {
    return;
  }

  const chaosSpinUrl =
    chaosDraftScreen.dataset.chaosSpinUrl || "/chaos-draft/spin";
  const chaosOpenUrl =
    chaosDraftScreen.dataset.chaosOpenUrl || "/chaos-draft/open";
  const chaosViewDataUrl =
    chaosDraftScreen.dataset.chaosViewDataUrl || "/chaos-draft/view-data";
  const chaosExportUrl =
    chaosDraftScreen.dataset.chaosExportUrl || "/chaos-draft/export";
  const chaosExportZipUrl =
    chaosDraftScreen.dataset.chaosExportZipUrl || "/chaos-draft/export-zip";
  const cardFaceDataUrl =
    chaosDraftScreen.dataset.cardFaceDataUrl || "/card-face-data";
  const printCardBacksEnabled = chaosDraftScreen.dataset.printCardBacks === "1";
  const busyOverlay = document.getElementById("chaosDraftBusyOverlay");
  const busyTitle = document.getElementById("chaosDraftBusyTitle");
  const busyText = document.getElementById("chaosDraftBusyText");
  const exportMainButton = document.getElementById("chaosExportMainButton");
  const exportMenuButton = document.getElementById("chaosExportMenuButton");
  const exportMenu = document.getElementById("chaosExportMenu");
  const exportCopyButton = document.getElementById("chaosExportCopyButton");
  const exportSaveButton = document.getElementById("chaosExportSaveButton");
  const inlineViewPanel = document.getElementById("chaosDraftInlineViewPanel");
  const inlineViewGrid = document.getElementById("chaosPackInlineGrid");
  const cardSizeSelect = document.getElementById("chaosCardSizeSelect");
  if (cardSizeSelect && inlineViewGrid) {
    const sizes = window.DeckadenceCardSizes;
    const preferenceKey = cardSizeSelect.dataset.sizePreference;
    let selectedSize = "auto";
    try { selectedSize = sizes.normalize(localStorage.getItem(preferenceKey)); } catch (_) {}
    function applyCardSize() {
      cardSizeSelect.value = String(selectedSize);
      inlineViewGrid.style.gridTemplateColumns = selectedSize === "auto"
        ? "repeat(auto-fill, minmax(min(100%, 230px), 1fr))"
        : `repeat(auto-fill, minmax(0, min(100%, ${sizes.pixels(selectedSize)}px)))`;
    }
    cardSizeSelect.addEventListener("change", () => {
      selectedSize = sizes.normalize(cardSizeSelect.value);
      try { localStorage.setItem(preferenceKey, String(selectedSize)); } catch (_) {}
      applyCardSize();
    });
    applyCardSize();
  }

  const inlineViewTitle = document.getElementById("chaosPackInlineTitle");
  const inlineViewSubtitle = document.getElementById("chaosPackInlineSubtitle");
  const inlineViewUpscaleButton = document.getElementById(
    "chaosPackInlineUpscaleButton",
  );
  const packZoomOverlay = document.getElementById("chaosPackZoomOverlay");
  const packZoomBackdrop = document.getElementById("chaosPackZoomBackdrop");
  const packZoomImage = document.getElementById("chaosPackZoomImage");
  const printExportPrintButton = document.getElementById(
    "printExportPrintButton",
  );

  if (window.iMomirPrintExportModal) {
    window.iMomirPrintExportModal.init({
      openButtonId: "chaosOpenButton",
      printUrl: chaosOpenUrl,
      exportZipUrl: chaosExportZipUrl,
    });
  }
  const openPrintInNewTab = chaosDraftScreen
    ? chaosDraftScreen.getAttribute("data-open-print-in-new-tab") === "1"
    : true;

  const soundEnabled = chaosDraftScreen
    ? chaosDraftScreen.getAttribute("data-sound-enabled") === "1"
    : true;

  const chaosExportFormat = chaosDraftScreen
    ? (
        chaosDraftScreen.getAttribute("data-chaos-export-format") || "none"
      ).toLowerCase()
    : "none";

  if (
    !spinCtaButton ||
    !spinnerShell ||
    !stage ||
    !message ||
    !idleCta ||
    !layout ||
    !busyOverlay ||
    !busyTitle ||
    !busyText
  ) {
    return;
  }

  // Allow clicking outside the busy modal to cancel
  busyOverlay.addEventListener("click", function (e) {
    if (
      e.target.classList.contains("chaos-draft-busy-overlay") ||
      e.target.classList.contains("chaos-draft-busy-backdrop")
    ) {
      cancelOpenPack("user-click-outside");
    }
  });

  let currentSpinResult = null;
  let animationInProgress = false;
  let openInProgress = false;
  let openAbortController = null;
  const sounds = window.createDraftTvSounds(soundEnabled, 1, chaosDraftScreen.dataset.soundProfile);
  const reveal = window.createDraftReveal(stage, sounds);
  const music = document.getElementById("draftMusicButton");
  if (music && soundEnabled) {
    const musicKey = "deckadence.chaosDraft.music";
    let musicOn = matchMedia("(pointer: fine)").matches;
    try {
      const saved = localStorage.getItem(musicKey);
      if (saved !== null) musicOn = saved === "1";
    } catch (_) {}

    function showMusicState() {
      music.setAttribute("aria-pressed", String(musicOn));
      music.title = musicOn ? "Turn off music on this device" : "Turn on music on this device";
    }

    async function startMusic() {
      sounds.enable();
      sounds.muteMusic(false);
      if (!await sounds.loop(music.dataset.musicUrl) && musicOn) {
        musicOn = false;
        showMusicState();
        music.title = "Music unavailable. Click to retry";
      }
    }

    showMusicState();
    // Start Web Audio from a user gesture, including a keyboard-activated spin.
    chaosDraftScreen.addEventListener("click", event => {
      if (musicOn && !music.contains(event.target)) startMusic();
    }, {once: true, capture: true});
    music.addEventListener("click", () => {
      musicOn = !musicOn;
      showMusicState();
      try { localStorage.setItem(musicKey, musicOn ? "1" : "0"); } catch (_) {}
      if (musicOn) startMusic();
      else sounds.muteMusic(true);
    });
  }

  const layoutKey = "deckadence.chaosDraft.tvLayout";

  function setLayout(tv) {
    chaosDraftScreen.classList.toggle("draft-tv-layout", tv);
    layout.setAttribute("aria-pressed", String(tv));
    layout.title = tv ? "Return to normal layout" : "Use TV layout on this device";
    reveal.resize();
  }
  let tvLayout = false;
  try { tvLayout = localStorage.getItem(layoutKey) === "1"; } catch (_) {}
  setLayout(tvLayout);
  layout.addEventListener("click", () => {
    tvLayout = !tvLayout;
    setLayout(tvLayout);
    try { localStorage.setItem(layoutKey, tvLayout ? "1" : "0"); } catch (_) {}
  });
  document.addEventListener("deckadence:draft-idle", event => {
    if (stage.matches(".idle, .returning")) reveal.identity(event.detail);
  });
  reveal.identity(window.draftTV.appearance());
  stage.hidden = false;
  let currentWinningPack = null;
  let selectedExportAction = "copy";
  let inlinePackViewLoaded = false;
  const cardSortSelect = document.getElementById("chaosCardSortSelect");
  const cardSorter = window.DeckadenceCardSorting.bindGrid({select: cardSortSelect, grid: inlineViewGrid,
    selector: ".chaos-pack-inline-card", preferenceKey: cardSortSelect?.dataset.sortPreference,
    isBusy: () => animationInProgress});
  const addPackCardsButton = document.querySelector("[data-pack-add-cards]");
  const packEditor = window.DeckadencePackEditor.create({
    url: "/chaos-draft/cards", button: addPackCardsButton, root: inlineViewGrid,
    canEdit: () => inlinePackViewLoaded && !openInProgress,
    refresh: loadInlinePackView,
  });
  let currentPackSavedToDb = false;
  let inlinePackFaceMetadataByUuid = {};
  let activeInlineZoomSourceImage = null;
  let activeInlineZoomFlipButton = null;

  const jackpotBoosterTypes = new Set(["collector", "vip", "premium"]);

  const jackpotSetCodes = new Set([
    "LEA", // Alpha
    "LEB", // Beta
    "2ED",
    "ARN",
    "LEG",
    "ATQ",
    "3ED",
    "30A",
    "PTK",
    "USG",
  ]);

  const badPackSetCodes = new Set(["HML", "PCY", "FEM", "DRK", "CHR"]);

  function showBusyOverlay(titleText, bodyText) {
    busyTitle.textContent = titleText || "Working";
    busyText.textContent = bodyText || "";
    busyOverlay.classList.remove("hidden");
    busyOverlay.setAttribute("aria-hidden", "false");
  }

  function hideBusyOverlay() {
    busyOverlay.classList.add("hidden");
    busyOverlay.setAttribute("aria-hidden", "true");
  }

  function setPackOpenedPresentation(opened) {
    if (addPackCardsButton) addPackCardsButton.hidden = !opened || !inlinePackViewLoaded;
    if (cardSizeSelect) cardSizeSelect.closest(".chaos-card-size-control").hidden = !opened || !inlinePackViewLoaded;
    if (cardSortSelect) {
      cardSortSelect.closest(".chaos-card-size-control").hidden = !opened || !inlinePackViewLoaded;
      cardSortSelect.disabled = animationInProgress;
    }
    if (viewButton) viewButton.classList.toggle("hidden", opened);
    const heading = document.querySelector(".campaign-opened-heading");
    if (heading) heading.textContent = opened
      ? "Your opened pack" : "Want to Open or Print your pack?";
  }

  function hideInlinePackView() {
    setPackOpenedPresentation(false);
    if (inlineViewPanel) {
      inlineViewPanel.classList.add("hidden");
    }

    if (inlineViewGrid) {
      inlineViewGrid.innerHTML = "";
    }

    if (inlineViewTitle) {
      inlineViewTitle.textContent = "Pack contents";
    }

    if (inlineViewSubtitle) {
      inlineViewSubtitle.textContent = "";
    }

    inlinePackViewLoaded = false;
  }

  function getInlinePackCardUuid(imageElement) {
    if (!imageElement) {
      return "";
    }

    const hostElement = imageElement.closest("[data-card-uuid]");

    return String(
      imageElement.dataset.cardUuid ||
        (hostElement ? hostElement.dataset.cardUuid : "") ||
        "",
    ).trim();
  }

  function getInlinePackFaceMetadata(imageElement) {
    const cardUuid = getInlinePackCardUuid(imageElement);

    if (!cardUuid) {
      return null;
    }

    return inlinePackFaceMetadataByUuid[cardUuid] || null;
  }

  function updateInlinePackFlipButtonFace(buttonElement, faceName) {
    if (!buttonElement) {
      return;
    }

    if (faceName === "back") {
      buttonElement.classList.add("chaos-pack-inline-flip-button-flipped");
      buttonElement.setAttribute("aria-label", "Show front face");
      buttonElement.setAttribute("title", "Show front face");
    } else {
      buttonElement.classList.remove("chaos-pack-inline-flip-button-flipped");
      buttonElement.setAttribute("aria-label", "Show back face");
      buttonElement.setAttribute("title", "Show back face");
    }
  }

  function setInlinePackImageFace(
    imageElement,
    metadata,
    faceName,
    flipButton,
  ) {
    if (!imageElement || !metadata) {
      return;
    }

    const targetFace = faceName === "back" ? "back" : "front";
    const targetSrc =
      targetFace === "back" ? metadata.back_src : metadata.front_src;
    const targetAlt =
      targetFace === "back" ? metadata.back_alt : metadata.front_alt;

    if (!targetSrc) {
      return;
    }

    if (window.DeckadenceCardEffects?.flip) {
      return window.DeckadenceCardEffects.flip(imageElement, () => {
        imageElement.src = targetSrc;
        imageElement.alt = targetAlt || imageElement.alt || "";
        imageElement.dataset.currentFace = targetFace;
        updateInlinePackFlipButtonFace(flipButton, targetFace);
      });
    }

    imageElement.classList.add("chaos-pack-inline-card-flipping");

    window.setTimeout(function () {
      imageElement.src = targetSrc;
      imageElement.alt = targetAlt || imageElement.alt || "";
      imageElement.dataset.currentFace = targetFace;
      updateInlinePackFlipButtonFace(flipButton, targetFace);
    }, 120);

    window.setTimeout(function () {
      imageElement.classList.remove("chaos-pack-inline-card-flipping");
    }, 300);
  }

  function flipInlinePackImage(imageElement, flipButton) {
    const metadata = getInlinePackFaceMetadata(imageElement);

    if (!metadata || !metadata.is_dual_faced || !metadata.back_src) {
      return;
    }

    const currentFace =
      imageElement.dataset.currentFace === "back" ? "back" : "front";
    const nextFace = currentFace === "back" ? "front" : "back";

    setInlinePackImageFace(imageElement, metadata, nextFace, flipButton);

    if (imageElement === packZoomImage && activeInlineZoomSourceImage) {
      const sourceButton = activeInlineZoomSourceImage
        .closest(".chaos-pack-inline-image-wrap")
        ?.querySelector(".chaos-pack-inline-flip-button");

      setInlinePackImageFace(
        activeInlineZoomSourceImage,
        metadata,
        nextFace,
        sourceButton,
      );
    }
  }

  function createInlinePackFlipButton(imageElement) {
    const metadata = getInlinePackFaceMetadata(imageElement);

    if (!metadata || !metadata.is_dual_faced || !metadata.back_src) {
      return null;
    }

    const button = document.createElement("button");
    button.type = "button";
    button.className = "chaos-pack-inline-flip-button";
    button.innerHTML = '<i class="fa-solid fa-rotate"></i>';
    button.setAttribute("aria-label", "Show back face");
    button.setAttribute("title", "Show back face");

    button.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      flipInlinePackImage(imageElement, button);
    });

    return button;
  }

  function addInlinePackFlipButtonToImage(imageElement) {
    const metadata = getInlinePackFaceMetadata(imageElement);

    if (!metadata || !metadata.is_dual_faced || !metadata.back_src) {
      return;
    }

    const imageWrap = imageElement.closest(".chaos-pack-inline-image-wrap");

    if (
      !imageWrap ||
      imageWrap.querySelector(".chaos-pack-inline-flip-button")
    ) {
      return;
    }

    imageWrap.classList.add("chaos-pack-inline-flip-host");
    imageElement.dataset.currentFace =
      imageElement.dataset.currentFace || "front";

    const button = createInlinePackFlipButton(imageElement);

    if (button) {
      imageWrap.appendChild(button);
    }
  }

  async function loadInlinePackFaceMetadata(cards) {
    const cardUuids = [];

    (cards || []).forEach(function (cardData) {
      const cardUuid = String(cardData.card_uuid || "").trim();

      if (cardUuid && !cardUuids.includes(cardUuid)) {
        cardUuids.push(cardUuid);
      }
    });

    inlinePackFaceMetadataByUuid = {};

    if (!cardUuids.length) {
      return;
    }

    try {
      const response = await fetch(cardFaceDataUrl, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          chaos_card_uuids: cardUuids,
        }),
      });

      const payload = await response.json();

      if (!response.ok || !payload.ok) {
        console.warn("Inline pack flip: card-face-data failed.", payload);
        return;
      }

      inlinePackFaceMetadataByUuid = payload.chaos_cards || {};
    } catch (error) {
      console.warn("Inline pack flip: card-face-data failed.", error);
    }
  }

  function openPackZoom(imageElement) {
    if (!packZoomOverlay || !packZoomImage || !imageElement) {
      return;
    }

    const metadata = getInlinePackFaceMetadata(imageElement);
    const currentFace =
      imageElement.dataset.currentFace === "back" ? "back" : "front";
    const imageSrc =
      currentFace === "back" && metadata
        ? metadata.back_src
        : imageElement.src || "";
    const imageAlt =
      currentFace === "back" && metadata
        ? metadata.back_alt
        : imageElement.alt || "Pack card image";

    if (!imageSrc) {
      return;
    }

    activeInlineZoomSourceImage = imageElement;

    packZoomImage.src = imageSrc;
    packZoomImage.alt = imageAlt;
    window.DeckadenceCardEffects?.copyToZoom(imageElement, packZoomImage);
    packZoomImage.dataset.cardUuid = getInlinePackCardUuid(imageElement);
    packZoomImage.dataset.currentFace = currentFace;

    if (activeInlineZoomFlipButton) {
      activeInlineZoomFlipButton.remove();
      activeInlineZoomFlipButton = null;
    }

    const zoomContent = packZoomImage.closest(".card-zoom-content");

    if (zoomContent) {
      zoomContent.classList.add("chaos-pack-inline-flip-host");

      if (metadata && metadata.is_dual_faced && metadata.back_src) {
        activeInlineZoomFlipButton = createInlinePackFlipButton(packZoomImage);

        if (activeInlineZoomFlipButton) {
          updateInlinePackFlipButtonFace(
            activeInlineZoomFlipButton,
            currentFace,
          );
          zoomContent.appendChild(activeInlineZoomFlipButton);
        }
      }
    }

    packZoomOverlay.classList.remove("hidden");
    packZoomOverlay.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
  }

  function closePackZoom() {
    if (!packZoomOverlay || !packZoomImage) {
      return;
    }

    if (activeInlineZoomFlipButton) {
      activeInlineZoomFlipButton.remove();
      activeInlineZoomFlipButton = null;
    }

    activeInlineZoomSourceImage = null;

    packZoomOverlay.classList.add("hidden");
    packZoomOverlay.setAttribute("aria-hidden", "true");
    packZoomImage.src = "";
    packZoomImage.alt = "";
    packZoomImage.dataset.cardUuid = "";
    packZoomImage.dataset.currentFace = "front";
    document.body.style.overflow = "";
  }

  function buildPackBadgeMarkup(cardData) {
    const badges = [];

    const specialBadges = Array.isArray(cardData.special_badges)
      ? cardData.special_badges
      : [];
    specialBadges.forEach(function (badgeText) {
      badges.push(`<span class="chaos-pack-inline-badge">${badgeText}</span>`);
    });

    return badges.join("");
  }

  function buildInlinePackUpscaleButtonMarkup(cardData) {
    const cardUuid = String(cardData.card_uuid || "").trim();

    const upscaleControlUrl = String(cardData.upscale_control_url || "").trim();

    if (!cardUuid || !upscaleControlUrl) {
      return "";
    }

    const activeClass = cardData.has_upscaled_image
      ? " imomir-upscale-card-active"
      : "";

    return `
            <button
                type="button"
                class="chaos-pack-inline-upscale-button imomir-upscale-card-button${activeClass}"
                data-card-uuid="${cardUuid}"
                data-upscale-control-url="${upscaleControlUrl}"
                title="Upscale Image"
                aria-label="Upscale Image"
            >
                <svg
                    viewBox="0 0 24 24"
                    class="imomir-upscale-icon"
                    aria-hidden="true"
                    focusable="false"
                >
                    <rect
                        x="3.5"
                        y="6"
                        width="13"
                        height="13"
                        rx="2"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.8"
                    ></rect>
                    <circle
                        cx="8"
                        cy="10"
                        r="1.4"
                        fill="currentColor"
                    ></circle>
                    <path
                        d="M5.5 16l3.1-3.2 2.5 2.4 2.1-2.2 3.2 3.1"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.6"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                    ></path>
                    <path
                        d="M18.5 11V4.5"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.9"
                        stroke-linecap="round"
                    ></path>
                    <path
                        d="M15.8 7.2l2.7-2.7 2.7 2.7"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.9"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                    ></path>
                </svg>
            </button>
        `;
  }

  function getInlinePackBatchUpscaleCardUuids() {
    if (!inlineViewGrid) {
      return [];
    }

    const seenCardUuids = new Set();
    const cardUuids = [];

    inlineViewGrid
      .querySelectorAll(".chaos-pack-inline-card[data-card-uuid]")
      .forEach(function (cardElement) {
        const cardUuid = String(cardElement.dataset.cardUuid || "").trim();

        if (!cardUuid || seenCardUuids.has(cardUuid)) {
          return;
        }

        seenCardUuids.add(cardUuid);
        cardUuids.push(cardUuid);
      });

    return cardUuids;
  }

  function refreshInlinePackCardImages(cardUuid) {
    if (!cardUuid) {
      return;
    }

    const refreshToken = String(Date.now());

    document
      .querySelectorAll(
        '.chaos-pack-inline-image[data-card-uuid="' +
          CSS.escape(cardUuid) +
          '"]',
      )
      .forEach(function (imageElement) {
        try {
          const imageUrl = new URL(imageElement.src, window.location.href);

          imageUrl.searchParams.set("_image_refresh", refreshToken);

          imageElement.src = imageUrl.toString();
        } catch (error) {}
      });

    if (
      packZoomImage &&
      getInlinePackCardUuid(packZoomImage) === cardUuid &&
      packZoomOverlay &&
      !packZoomOverlay.classList.contains("hidden")
    ) {
      try {
        const zoomUrl = new URL(packZoomImage.src, window.location.href);

        zoomUrl.searchParams.set("_image_refresh", refreshToken);

        packZoomImage.src = zoomUrl.toString();
      } catch (error) {}
    }
  }

  function setInlinePackUpscaleIndicatorActive(cardUuid, isActive) {
    if (!cardUuid) {
      return;
    }

    document
      .querySelectorAll(
        '.chaos-pack-inline-upscale-button[data-card-uuid="' +
          CSS.escape(cardUuid) +
          '"]',
      )
      .forEach(function (buttonElement) {
        buttonElement.classList.toggle(
          "imomir-upscale-card-active",
          Boolean(isActive),
        );
      });
  }

  async function refreshInlinePackUpscaleResults() {
    if (!inlineViewGrid) {
      return;
    }

    const response = await fetch(chaosViewDataUrl, {
      method: "GET",
      headers: {
        Accept: "application/json",
      },
      cache: "no-store",
    });

    const payload = await response.json();

    if (!response.ok || !payload.ok) {
      throw new Error(
        payload.message || "Failed to refresh Upscaled card images.",
      );
    }

    const cards = Array.isArray(payload.cards) ? payload.cards : [];

    cards.forEach(function (cardData) {
      const cardUuid = String(cardData.card_uuid || "").trim();

      if (!cardUuid) {
        return;
      }

      const visibleCard = inlineViewGrid.querySelector(
        '.chaos-pack-inline-card[data-card-uuid="' +
          CSS.escape(cardUuid) +
          '"]',
      );

      if (!visibleCard) {
        return;
      }

      refreshInlinePackCardImages(cardUuid);
      setInlinePackUpscaleIndicatorActive(
        cardUuid,
        Boolean(cardData.has_upscaled_image),
      );
    });
  }

  async function renderInlinePackView(payload) {
    if (!inlineViewPanel || !inlineViewGrid || !payload) {
      return;
    }

    // Reveal the end of the pack first without changing its saved/export order.
    packEditor.setRevision(payload.pack_edit_revision);
    const cards = Array.isArray(payload.cards) ? [...payload.cards].reverse() : [];
    await loadInlinePackFaceMetadata(cards);

    if (inlineViewTitle) {
      inlineViewTitle.textContent =
        payload.pack_display_name || "Pack contents";
    }

    if (inlineViewSubtitle) {
      const subtitleParts = [];
      subtitleParts.push(`${payload.pack_total_cards || cards.length} cards`);

      if (payload.bonus_pack_opened) {
        subtitleParts.push("Bonus pack opened");
      }

      inlineViewSubtitle.textContent = subtitleParts.join(" • ");
    }

    inlineViewGrid.innerHTML = "";

    cards.forEach(function (cardData, cardIndex) {
      const cardElement = document.createElement("div");
      cardElement.className = "chaos-pack-inline-card";
      cardElement.dataset.packCardId = cardData.pack_card_id;
      cardElement.dataset.cardUuid = cardData.card_uuid || "";
      cardElement.dataset.trackingCard = "1";
      cardElement.dataset.cardName = cardData.card_name || "";
      cardElement.dataset.cardRarity = cardData.rarity || "";
      cardElement.dataset.cardManaValue = cardData.mana_value ?? "";
      cardElement.dataset.cardColorIdentity = cardData.color_identity_json || "[]";
      cardElement.dataset.cardTypeLine = cardData.type_line || "";
      cardElement.dataset.packOrder = cardIndex;

      const badgesMarkup = buildPackBadgeMarkup(cardData);
      const upscaleButtonMarkup = buildInlinePackUpscaleButtonMarkup(cardData);

      cardElement.innerHTML = `
                <div class="chaos-pack-inline-image-wrap" data-card-effects data-is-foil="${Number(cardData.sheet_is_foil) === 1 || cardData.finish_type === 'foil' ? 1 : 0}" data-card-uuid="${cardData.card_uuid || ""}">
                    <img
                        src="${cardData.image_src}"
                        alt="${cardData.card_name}"
                        class="chaos-pack-inline-image"
                        role="button"
                        tabindex="0"
                        data-card-uuid="${cardData.card_uuid || ""}"
                    >
                </div>
                <div class="chaos-pack-inline-info">
                    <div class="chaos-pack-inline-name-row">
                        <div class="chaos-pack-inline-name">${cardData.card_name}</div>
                        ${upscaleButtonMarkup}
                    </div>
                    <div class="chaos-pack-inline-meta-row">${badgesMarkup}</div>
                </div>
            `;

      const imageElement = cardElement.querySelector(
        ".chaos-pack-inline-image",
      );
      if (imageElement) {
        imageElement.dataset.currentFace = "front";
        window.DeckadenceCardEffects?.attach(imageElement.parentElement,
          inlinePackFaceMetadataByUuid[cardData.card_uuid] || {});

        imageElement.addEventListener("click", function () {
          openPackZoom(imageElement);
        });

        imageElement.addEventListener("keydown", function (event) {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openPackZoom(imageElement);
          }
        });

        addInlinePackFlipButtonToImage(imageElement);
      }

      inlineViewGrid.appendChild(cardElement);
      if (payload.display_pack_prices) {
        const prices = document.createElement("button");
        prices.type = "button";
        prices.className = "chaos-pack-inline-price";
        cardElement.querySelector(".chaos-pack-inline-meta-row").prepend(prices);
        window.DeckadencePrices?.mount(prices, cardData, cardData.prices, payload.pack_price_source);
      }
    });

    if (inlineViewUpscaleButton) {
      inlineViewUpscaleButton.disabled = cards.length === 0;
    }

    inlineViewPanel.classList.remove("hidden");
    inlinePackViewLoaded = true;
    cardSorter?.apply();
    if (addPackCardsButton) addPackCardsButton.hidden = false;
  }

  async function setPackRouletteExpanded(expanded) {
    if (spinnerShell.classList.contains("hidden") !== expanded) return;
    spinnerShell.classList.remove("hidden");
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reducedMotion && typeof spinnerShell.animate === "function") {
      const previousOverflow = spinnerShell.style.overflow;
      spinnerShell.style.overflow = "hidden";
      const full = { height: `${spinnerShell.getBoundingClientRect().height}px`, opacity: 1 };
      const closed = { height: "0px", opacity: 0 };
      const transition = spinnerShell.animate(expanded ? [closed, full] : [full, closed],
        { duration: 360, easing: "cubic-bezier(.4,0,.2,1)", fill: "both" });
      try {
        await transition.finished;
      } finally {
        spinnerShell.classList.toggle("hidden", !expanded);
        transition.cancel();
        spinnerShell.style.overflow = previousOverflow;
      }
    } else {
      spinnerShell.classList.toggle("hidden", !expanded);
    }
  }

  // Animate the existing grid, so every card finishes in its normal position.
  async function animatePackOpening(packImage) {
    await animateDeckadencePackOpening(inlineViewGrid, packImage);
  }

  async function loadInlinePackView() {
    const response = await fetch(chaosViewDataUrl, {
      method: "GET",
      headers: {
        Accept: "application/json",
      },
    });

    const payload = await response.json();

    if (!response.ok || !payload.ok) {
      throw new Error(payload.message || "Failed to load pack view.");
    }

    await renderInlinePackView(payload);
  }

  function resetOpenPackUiState() {
    hideBusyOverlay();

    openInProgress = false;
    openAbortController = null;

    if (viewButton) {
      viewButton.disabled = false;
      viewButton.classList.remove("action-button-loading");
      viewButton.textContent = "Open";
    }

    if (openButton) {
      openButton.disabled = false;
      openButton.classList.remove("action-button-loading");
      openButton.textContent = "Print / Export";
    }

    setSavePackButtonState(false);

    if (exportMainButton) {
      exportMainButton.disabled = chaosExportFormat === "none";
    }

    if (exportMenuButton) {
      exportMenuButton.disabled = chaosExportFormat === "none";
    }

    if (nextButton) {
      nextButton.disabled = false;
    }

    if (currentSpinResult) {
      spinCtaButton.disabled = true;
    } else {
      spinCtaButton.disabled = false;
    }
  }

  function cancelOpenPack(reason) {
    if (openAbortController) {
      try {
        openAbortController.abort();
      } catch (e) {}
    }

    resetOpenPackUiState();

    if (reason) {
      console.warn("Chaos Draft open cancelled:", reason);
    }
  }

  function isBigWinPack(packInfo) {
    if (!packInfo) {
      return false;
    }

    const boosterName = String(packInfo.booster_name || "")
      .trim()
      .toLowerCase();
    const setCode = String(packInfo.set_code || "")
      .trim()
      .toUpperCase();

    if (jackpotBoosterTypes.has(boosterName)) {
      return true;
    }

    if (jackpotSetCodes.has(setCode)) {
      return true;
    }

    return false;
  }

  function isBadPack(packInfo) {
    if (!packInfo) {
      return false;
    }

    const setCode = String(packInfo.set_code || "")
      .trim()
      .toUpperCase();

    return badPackSetCodes.has(setCode);
  }

  function winningEffect(packInfo) {
    if (isBadPack(packInfo)) {
      return "badpack";
    }

    if (isBigWinPack(packInfo)) {
      return "jackpot";
    }

    return "normal";
  }

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      cancelOpenPack("escape-key");
    }
  });

  window.addEventListener("pageshow", function () {
    resetOpenPackUiState();
  });

  window.addEventListener("pagehide", function () {
    hideBusyOverlay();
  });

  function closeExportMenu() {
    if (!exportMenu || !exportMenuButton) {
      return;
    }

    exportMenu.classList.add("hidden");
    exportMenuButton.setAttribute("aria-expanded", "false");
  }

  function toggleExportMenu() {
    if (!exportMenu || !exportMenuButton || exportMenuButton.disabled) {
      return;
    }

    const willOpen = exportMenu.classList.contains("hidden");
    exportMenu.classList.toggle("hidden", !willOpen);
    exportMenuButton.setAttribute("aria-expanded", willOpen ? "true" : "false");
  }

  function applySelectedExportActionUi() {
    if (exportCopyButton) {
      exportCopyButton.classList.toggle(
        "chaos-export-menu-item-active",
        selectedExportAction === "copy",
      );
    }

    if (exportSaveButton) {
      exportSaveButton.classList.toggle(
        "chaos-export-menu-item-active",
        selectedExportAction === "save",
      );
    }

    if (exportMainButton) {
      exportMainButton.textContent =
        selectedExportAction === "save" ? "Save" : "Copy";
    }
  }

  function setSelectedExportAction(actionName) {
    const normalizedAction = String(actionName || "")
      .trim()
      .toLowerCase();

    if (normalizedAction !== "copy" && normalizedAction !== "save") {
      return;
    }

    selectedExportAction = normalizedAction;
    applySelectedExportActionUi();
  }

  async function runSelectedExportAction() {
    if (selectedExportAction === "save") {
      await requestChaosExport(true);
      return;
    }

    await requestChaosExport(false);
  }

  async function copyTextToClipboard(textValue) {
    const normalizedText = String(textValue || "");

    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(normalizedText);
        return true;
      } catch (error) {
        // Fall through to legacy copy method.
      }
    }

    const hiddenTextArea = document.createElement("textarea");
    hiddenTextArea.value = normalizedText;
    hiddenTextArea.setAttribute("readonly", "");
    hiddenTextArea.style.position = "fixed";
    hiddenTextArea.style.top = "-1000px";
    hiddenTextArea.style.left = "-1000px";
    hiddenTextArea.style.opacity = "0";
    hiddenTextArea.style.pointerEvents = "none";

    document.body.appendChild(hiddenTextArea);

    try {
      hiddenTextArea.focus();
      hiddenTextArea.select();
      hiddenTextArea.setSelectionRange(0, hiddenTextArea.value.length);

      const copySucceeded = document.execCommand("copy");

      if (!copySucceeded) {
        throw new Error("Legacy clipboard copy command failed.");
      }

      return true;
    } finally {
      document.body.removeChild(hiddenTextArea);
    }
  }

  function setSavePackButtonState(isBusy, savedText) {
    if (!savePackButton) {
      return;
    }

    savePackButton.disabled =
      Boolean(isBusy) || !currentSpinResult || currentPackSavedToDb;
    savePackButton.classList.toggle("action-button-loading", Boolean(isBusy));

    if (savedText) {
      savePackButton.textContent = savedText;
    } else if (currentPackSavedToDb) {
      savePackButton.textContent = "Saved";
    } else {
      savePackButton.textContent = "Save";
    }
  }

  async function saveCurrentPackToDb(showAlertOnSuccess) {
    if (!savePackButton) {
      return null;
    }

    if (!currentSpinResult || animationInProgress) {
      throw new Error("No completed Chaos Draft pack is ready to save.");
    }

    if (currentPackSavedToDb) {
      return {
        ok: true,
        already_saved: true,
        message: "Pack was already saved.",
      };
    }

    setSavePackButtonState(true, "Saving...");

    try {
      const response = await fetch("/chaos-draft/save-pack", {
        method: "POST",
        headers: {
          Accept: "application/json",
        },
      });

      const payload = await response.json();

      if (!response.ok || !payload.ok) {
        throw new Error(payload.message || "Failed to save pack.");
      }

      currentPackSavedToDb = true;
      setSavePackButtonState(false, "Saved");

      if (showAlertOnSuccess) {
        window.alert(
          payload.message || "Pack saved to the Pack Tracking Database.",
        );
      }

      return payload;
    } catch (error) {
      currentPackSavedToDb = false;
      setSavePackButtonState(false, "Save");
      throw error;
    }
  }

  async function requestChaosExport(saveToFile) {
    const response = await fetch(chaosExportUrl, {
      method: "POST",
      headers: {
        Accept: "application/json",
      },
    });

    const payload = await response.json();

    if (!response.ok || !payload.ok) {
      throw new Error(payload.message || "Failed to export Chaos Draft pack.");
    }

    if (saveToFile) {
      window.location.href = payload.download_url;
      return;
    }

    await copyTextToClipboard(payload.export_text);
  }

  function hideOpenRow() {
    if (openRow) {
      openRow.classList.remove("chaos-draft-open-row-visible");
    }

    if (viewButton) {
      viewButton.disabled = true;
      viewButton.classList.remove("action-button-loading");
      viewButton.textContent = "Open";
    }

    if (openButton) {
      openButton.disabled = true;
      openButton.classList.remove("action-button-loading");
      openButton.textContent = "Print / Export";
    }

    if (savePackButton) {
      savePackButton.disabled = true;
      savePackButton.classList.remove("action-button-loading");
      savePackButton.textContent = "Save";
    }

    if (exportMainButton) {
      exportMainButton.disabled = true;
    }

    if (exportMenuButton) {
      exportMenuButton.disabled = true;
    }

    closeExportMenu();
  }

  function showOpenRow() {
    if (openRow) {
      openRow.classList.add("chaos-draft-open-row-visible");
    }

    if (viewButton) {
      viewButton.disabled = false;
      viewButton.classList.remove("action-button-loading");
      viewButton.textContent = "Open";
    }

    if (openButton) {
      openButton.disabled = false;
      openButton.classList.remove("action-button-loading");
      openButton.textContent = "Print / Export";
    }

    setSavePackButtonState(false);

    if (exportMainButton) {
      exportMainButton.disabled = chaosExportFormat === "none";
    }

    if (exportMenuButton) {
      exportMenuButton.disabled = chaosExportFormat === "none";
    }
  }

  function updateStageSummary(selected) {
    document.dispatchEvent(new CustomEvent('deckadence:pack-summary', { detail: selected ? {
      name: currentWinningPack?.display_name || '',
      type: currentWinningPack?.booster_name || '',
      count: currentSpinResult?.opened_pack_total_cards
    } : null }));
  }

  function setButtonsForIdle() {
    updateStageSummary(false);
    spinCtaButton.disabled = openInProgress;
    idleCta.classList.remove("hidden");
    idleCta.classList.remove("chaos-draft-idle-cta-sinking");

    hideOpenRow();

    if (nextButton) {
      nextButton.disabled = false;
    }
  }

  function setButtonsForComplete() {
    updateStageSummary(true);
    spinCtaButton.disabled = openInProgress;
    idleCta.classList.add("hidden");

    showOpenRow();

    if (nextButton) {
      nextButton.disabled = false;
    }
  }

  function runSpinAnimation(result) {
    if (!result.display_packs?.[result.winning_stop_index]) {
      throw new Error("Chaos Draft spin failed to resolve the winning pack.");
    }
    currentWinningPack = result.winning_pack;
    const state = window.draftTV.spin(result, winningEffect(currentWinningPack));
    stage.classList.remove("idle");
    reveal.identity(state);
    reveal.play(state, true, () => {
      animationInProgress = false;
      setButtonsForComplete();
    });
  }

  function showCampaignEmptyState(state) {
    if (!state || typeof deckadenceMessageCards !== "function") return;
    stage.hidden = true;
    const exhausted = state === "exhausted";
    animationInProgress = false;
    setButtonsForIdle();
    spinnerShell.classList.remove("hidden");
    idleCta.classList.add("hidden");
    const wheelWindow = spinnerShell.querySelector(".chaos-draft-spinner-window");
    wheelWindow.append(message);
    message.replaceChildren();
    message.classList.add("chaos-empty-insert");
    message.classList.remove("hidden");
    const action = document.createElement("button");
    action.type = "button";
    action.className = "chaos-empty-insert-button";
    action.append(deckadenceMessageCards({
      title: ["No", "Packs", exhausted ? "Left!" : "Exist!"], titleSize: 78, subtitleSize: 22,
      footer: "Deckadence Chaos Draft",
      number: "0404", edition: "SORRY * EN",
      subtitle: exhausted ? ["Click Here to", "Start a New Draft!"] : ["Click Here to", "Add Packs!"],
      themed: true,
      baseUrl: "/static/img/inserts/deckadence-gold-no-foil.svg",
      overlayUrl: "/static/img/inserts/deckadence-foil-overlay.svg"
    }));
    action.addEventListener("click", () => {
      const target = document.querySelector(exhausted ? "#campaignNewDraftButton" : '[data-help-id="chaos_manage_packs"]');
      target?.click();
    });
    const selection = document.createElement("div");
    selection.className = "chaos-empty-selection chaos-pack-card-winning";
    const emptyPointer = new Image();
    emptyPointer.src = wheelWindow.dataset.pointer;
    emptyPointer.className = "chaos-empty-selection-pointer";
    emptyPointer.alt = "";
    selection.append(emptyPointer, action);
    message.append(selection);
    const summary = document.getElementById("campaignStagePackName");
    if (summary) summary.textContent = exhausted ? "No packs left. Start a new draft!" : "No packs exist. Add packs to this campaign!";
  }

  async function runSpin() {
    if (animationInProgress) {
      return;
    }

    sounds.press();
    currentSpinResult = null;
    currentPackSavedToDb = false;
    animationInProgress = true;

    hideOpenRow();

    idleCta.classList.add("chaos-draft-idle-cta-sinking");
    spinCtaButton.disabled = true;

    if (nextButton) {
      nextButton.disabled = true;
    }

    message.classList.add("hidden");
    message.classList.remove("chaos-empty-insert", "chaos-draft-spinner-window");
    spinnerShell.classList.remove("hidden");

    window.setTimeout(async function () {
      try {
        idleCta.classList.add("hidden");

        const response = await fetch(chaosSpinUrl, {
          method: "POST",
          headers: {
            Accept: "application/json",
          },
        });

        const payload = await response.json();

        if (!response.ok || !payload.ok) {
          if (payload.empty_state) {
            window.draftTV.idle(payload.empty_state);
            showCampaignEmptyState(payload.empty_state);
            return;
          }
          throw new Error(
            payload.message || "Failed to spin Chaos Draft packs.",
          );
        }

        currentSpinResult = payload.spin_result;

        if (
          !currentSpinResult ||
          !currentSpinResult.winning_pack ||
          !currentSpinResult.chosen_variant
        ) {
          throw new Error("Chaos Draft spin result was incomplete.");
        }

        runSpinAnimation(currentSpinResult);
      } catch (error) {
        reveal.stop();
        stage.classList.add("idle");
        animationInProgress = false;
        message.classList.remove("hidden");
        idleCta.classList.remove("hidden");
        idleCta.classList.remove("chaos-draft-idle-cta-sinking");
        message.textContent =
          error.message || "Failed to spin Chaos Draft packs.";
        setButtonsForIdle();
      }
    }, 180);
  }

  async function runNext(advancePlayer = false) {
    if (animationInProgress || openInProgress) {
      return;
    }

    animationInProgress = true;
    if (nextButton) nextButton.disabled = true;
    if (advancePlayer) {
      try {
        await window.advanceChaosCampaignPlayer();
      } catch (error) {
        animationInProgress = false;
        if (cardSortSelect) cardSortSelect.disabled = false;
        cardSorter?.apply();
        if (nextButton) nextButton.disabled = false;
        window.alert(error.message || "Failed to select next player.");
        return;
      }
    }
    hideBusyOverlay();
    currentWinningPack = null;
    currentSpinResult = null;
    stage.hidden = false;
    spinCtaButton.disabled = true;
    idleCta.classList.remove("hidden", "chaos-draft-idle-cta-sinking");
    message.classList.add("hidden");
    hideOpenRow();
    const returning = reveal.toIdle(spinCtaButton.querySelector(".chaos-draft-spin-logo"));
    window.draftTV.idle();
    currentPackSavedToDb = false;

    await Promise.all([
      returning,
      fetch("/chaos-draft/next", {
        method: "POST",
        headers: {
          Accept: "application/json",
        },
      }).catch(() => {}),
    ]);

    hideInlinePackView();
    closePackZoom();
    try {
      await setPackRouletteExpanded(true);
    } finally {
      animationInProgress = false;
      setButtonsForIdle();
    }
  }

  const nextPlayerButton = document.getElementById("chaosNextPlayerButton");
  if (nextPlayerButton && nextButton) {
    const syncNextPlayerButton = () => {
      const players = document.querySelectorAll('#campaignPlayerSelect option[value]:not([value=""])');
      nextPlayerButton.disabled = nextButton.disabled || !players.length;
    };
    new MutationObserver(syncNextPlayerButton).observe(nextButton, { attributes: true, attributeFilter: ["disabled"] });
    syncNextPlayerButton();
    nextPlayerButton.addEventListener("click", () => runNext(true));
  }

  spinCtaButton.addEventListener("click", function () {
    runSpin();
  });

  if (nextButton) {
    nextButton.addEventListener("click", function () {
      runNext();
    });
  }

  if (inlineViewUpscaleButton) {
    inlineViewUpscaleButton.addEventListener("click", function () {
      const cardUuids = getInlinePackBatchUpscaleCardUuids();

      if (!cardUuids.length) {
        window.alert("This pack does not contain any cards to upscale.");
        return;
      }

      if (
        !window.iMomirUpscaleBatch ||
        !window.iMomirUpscaleBatch.requestCards
      ) {
        window.alert("Batch Upscale controls are not available.");
        return;
      }

      const packDisplayName =
        String(
          inlineViewTitle ? inlineViewTitle.textContent : "this pack",
        ).trim() || "this pack";

      window.iMomirUpscaleBatch.requestCards(cardUuids, {
        title: "Batch Upscale Pack",
        sourceLabel: packDisplayName,
        message:
          "Upscale all " +
          cardUuids.length +
          " card(s) currently shown in " +
          packDisplayName +
          "?",
        hidePageRefresh: true,
        onComplete: function () {
          refreshInlinePackUpscaleResults().catch(function (error) {
            console.error(
              "Could not refresh Upscaled card images after Batch Upscale.",
              error,
            );
          });
        },
      });
    });
  }

  document.addEventListener("imomir:card-image-refreshed", function (event) {
    const detail = event.detail || {};
    const cardUuid = String(detail.cardUuid || "").trim();

    if (!cardUuid || !detail.imageChanged) {
      return;
    }

    refreshInlinePackCardImages(cardUuid);
  });

  if (viewButton) {
    viewButton.addEventListener("click", async function () {
      if (!currentSpinResult || animationInProgress || openInProgress) {
        window.alert("No completed Chaos Draft spin is ready to view.");
        return;
      }

      try {
        animationInProgress = true;
        if (nextButton) nextButton.disabled = true;
        viewButton.disabled = true;
        viewButton.classList.add("action-button-loading");
        viewButton.textContent = "Loading...";
        setPackOpenedPresentation(true);

        const packImage = stage.querySelector(".rc-face img");
        const alreadyOpen = inlinePackViewLoaded;
        if (!alreadyOpen) inlineViewGrid.style.visibility = "hidden";
        await loadInlinePackView();
        if (!alreadyOpen) {
          inlineViewGrid.style.visibility = "hidden";
          await setPackRouletteExpanded(false);
          const openingTop = spinnerShell.closest(".campaign-draft-stage") || inlineViewPanel;
          openingTop.scrollIntoView({ behavior: "instant", block: "start" });
          await animatePackOpening(packImage);
          reveal.stop();
        }
      } catch (error) {
        window.alert(error.message || "Failed to load pack view.");
      } finally {
        setPackOpenedPresentation(inlinePackViewLoaded);
        inlineViewGrid.style.visibility = "";
        animationInProgress = false;
        if (nextButton) nextButton.disabled = false;
        viewButton.disabled = false;
        viewButton.classList.remove("action-button-loading");
        viewButton.textContent = "Open";
      }
    });
  }

  if (printExportPrintButton) {
    printExportPrintButton.addEventListener("click", function () {
      if (
        autoSavePackToggle &&
        autoSavePackToggle.checked &&
        savePackButton &&
        !currentPackSavedToDb
      ) {
        saveCurrentPackToDb(false).catch(function (saveError) {
          console.error(saveError);
          setSavePackButtonState(false, "Save Failed");

          setTimeout(function () {
            if (!currentPackSavedToDb) {
              setSavePackButtonState(false, "Save");
            }
          }, 2200);
        });
      }
    });
  }

  if (savePackButton) {
    savePackButton.addEventListener("click", async function () {
      try {
        await saveCurrentPackToDb(false);
      } catch (error) {
        console.error(error);
        setSavePackButtonState(false, "Save Failed");

        setTimeout(function () {
          if (!currentPackSavedToDb) {
            setSavePackButtonState(false, "Save");
          }
        }, 2200);
      }
    });
  }

  if (exportMainButton) {
    exportMainButton.addEventListener("click", async function () {
      try {
        await runSelectedExportAction();
      } catch (error) {
        window.alert(error.message || "Failed to export Chaos Draft pack.");
      }
    });
  }

  if (exportMenuButton) {
    exportMenuButton.addEventListener("click", function (event) {
      event.stopPropagation();
      toggleExportMenu();
    });
  }

  if (exportCopyButton) {
    exportCopyButton.addEventListener("click", async function () {
      setSelectedExportAction("copy");
      closeExportMenu();

      try {
        await runSelectedExportAction();
      } catch (error) {
        window.alert(error.message || "Failed to export Chaos Draft pack.");
      }
    });
  }

  if (exportSaveButton) {
    exportSaveButton.addEventListener("click", async function () {
      setSelectedExportAction("save");
      closeExportMenu();

      try {
        await runSelectedExportAction();
      } catch (error) {
        window.alert(error.message || "Failed to export Chaos Draft pack.");
      }
    });
  }

  document.addEventListener("click", function () {
    closeExportMenu();
  });

  if (exportMenu) {
    exportMenu.addEventListener("click", function (event) {
      event.stopPropagation();
    });
  }

  if (packZoomOverlay) {
    packZoomOverlay.addEventListener("click", function (event) {
      if (
        event.target &&
        event.target.closest &&
        event.target.closest(".chaos-pack-inline-flip-button")
      ) {
        return;
      }

      closePackZoom();
    });
  }

  if (packZoomBackdrop) {
    packZoomBackdrop.addEventListener("click", function () {
      closePackZoom();
    });
  }

  document.addEventListener("keydown", function (event) {
    if (
      event.key === "Escape" &&
      packZoomOverlay &&
      !packZoomOverlay.classList.contains("hidden")
    ) {
      closePackZoom();
    }
  });

  setSelectedExportAction("copy");

  spinnerShell.classList.remove("hidden");
  idleCta.classList.remove("hidden");
  idleCta.classList.remove("chaos-draft-idle-cta-sinking");
  message.classList.add("hidden");
  hideBusyOverlay();
  hideInlinePackView();
  closePackZoom();
  hideOpenRow();
  setButtonsForIdle();
  showCampaignEmptyState(chaosDraftScreen.dataset.emptyState);
}
