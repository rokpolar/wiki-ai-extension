<script>
  // 이미지 선택·드래그앤드롭 UI — 드롭존 안에 썸네일 표시
  export let imageInput;
  export let selectedFiles = [];
  export let dragActive = false;
  export let maxImages = 4;
  export let label = "이미지";
  export let addLabel = "사진 추가";
  export let syncFiles;
  export let setDroppedFiles;
  export let removeFile;

  // 같은 File 객체에 대해 항상 같은 object URL을 반환해 불필요한 재생성을 방지합니다
  const urlCache = new Map();
  function previewUrl(file) {
    const key = `${file.name}_${file.size}_${file.lastModified}`;
    if (!urlCache.has(key)) {
      urlCache.set(key, URL.createObjectURL(file));
    }
    return urlCache.get(key);
  }

  function openFilePicker() {
    imageInput?.click();
  }

  function handleDropzoneClick() {
    if (selectedFiles.length === 0) {
      openFilePicker();
    }
  }

  function handleDropzoneKeydown(event) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      handleDropzoneClick();
    }
  }

  function handleDragEnter(event) {
    event.preventDefault();
    dragActive = true;
  }

  function handleDragOver(event) {
    event.preventDefault();
    dragActive = true;
  }

  function handleDragLeave(event) {
    event.preventDefault();
    dragActive = false;
  }

  function handleDrop(event) {
    event.preventDefault();
    dragActive = false;
    setDroppedFiles(event.dataTransfer.files);
  }

  $: slotCount =
    selectedFiles.length + (selectedFiles.length < maxImages ? 1 : 0);
</script>

<div class="image-upload-field">
  <div class="image-upload-header">
    <span>{label}</span>
    <span class="count-badge" class:at-max={selectedFiles.length >= maxImages}>
      {selectedFiles.length}/{maxImages}장
    </span>
  </div>

  <div
    class="dropzone"
    class:active={dragActive}
    class:has-files={selectedFiles.length > 0}
    role="button"
    tabindex="0"
    on:click={handleDropzoneClick}
    on:keydown={handleDropzoneKeydown}
    on:dragenter={handleDragEnter}
    on:dragover={handleDragOver}
    on:dragleave={handleDragLeave}
    on:drop={handleDrop}
  >
    {#if selectedFiles.length > 0}
      <div class="thumb-grid" data-slots={slotCount}>
        {#each selectedFiles as file, i (file.name + "_" + file.size)}
          <div class="image-thumb">
            <img src={previewUrl(file)} alt={file.name} />
            <button
              type="button"
              class="thumb-remove"
              on:click|stopPropagation={() => removeFile(i)}
              aria-label="{file.name} 제거"
            >×</button>
            <span class="thumb-name" title={file.name}>{file.name}</span>
          </div>
        {/each}

        {#if selectedFiles.length < maxImages}
          <button
            type="button"
            class="image-thumb add-slot"
            class:active={dragActive}
            on:click|stopPropagation={openFilePicker}
          >
            <span class="add-icon">+</span>
            <small>{addLabel}</small>
          </button>
        {/if}
      </div>
    {:else if maxImages === 1}
      <div class="dropzone-prompt dropzone-prompt-plus" aria-label="대표 사진 선택">
        <span class="add-icon">+</span>
      </div>
    {:else}
      <div class="dropzone-prompt">
        <span class="dropzone-prompt-title">이미지를 끌어오거나<br />클릭해서 선택</span>
        <small>최대 {maxImages}장 / JPG, PNG, GIF, WebP</small>
      </div>
    {/if}
  </div>

  <input
    bind:this={imageInput}
    class="file-input"
    type="file"
    accept="image/*"
    multiple
    on:change={syncFiles}
  />
</div>

<style>
  .image-upload-field {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    container-type: inline-size;
  }

  .image-upload-header {
    display: flex;
    align-items: center;
    gap: 3px;
    flex-wrap: nowrap;
    min-width: 0;
    font-size: clamp(0.65rem, 7.2cqw, 0.875rem);
    font-weight: 400;
    line-height: 1.2;
    color: var(--text);
  }

  .image-upload-header > span:first-child {
    flex: 0 1 auto;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .count-badge {
    flex-shrink: 0;
    padding: 0.1em 0.35em;
    border-radius: 0;
    background: var(--surface-soft);
    color: var(--muted);
    font-size: 0.9em;
    font-weight: 600;
    line-height: 1.2;
    white-space: nowrap;
    transition: background 0.2s, color 0.2s;
  }

  .count-badge.at-max {
    background: var(--orange, #f24405);
    color: #fff;
  }

  .dropzone.has-files {
    display: flex;
    align-items: stretch;
    text-align: left;
    cursor: default;
    overflow: hidden;
  }

  .dropzone-prompt {
    display: grid;
    gap: 5px;
    place-content: center;
    height: 100%;
    min-height: 0;
    cursor: pointer;
    font-weight: 400;
  }

  .dropzone-prompt-title {
    font-weight: 400;
  }

  .dropzone-prompt small {
    font-weight: 400;
    color: var(--placeholder);
  }

  .dropzone-prompt-plus {
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    color: var(--muted);
  }

  .dropzone-prompt-plus .add-icon {
    font-size: clamp(1.25rem, 12cqw, 1.75rem);
    line-height: 1;
    font-weight: 300;
  }

  .thumb-grid {
    display: grid;
    gap: 4px;
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }

  .thumb-grid[data-slots="1"] {
    grid-template-columns: 1fr;
    grid-template-rows: 1fr;
  }

  .thumb-grid[data-slots="2"] {
    grid-template-columns: repeat(2, 1fr);
    grid-template-rows: 1fr;
  }

  .thumb-grid[data-slots="3"] {
    grid-template-columns: repeat(3, 1fr);
    grid-template-rows: 1fr;
  }

  .thumb-grid[data-slots="4"] {
    grid-template-columns: repeat(2, 1fr);
    grid-template-rows: repeat(2, 1fr);
  }

  .image-thumb {
    position: relative;
    width: 100%;
    height: 100%;
    min-width: 0;
    min-height: 0;
    border-radius: 0;
    overflow: hidden;
    border: 1px solid var(--line);
    background: var(--surface-soft);
  }

  .image-thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }

  .thumb-remove {
    position: absolute;
    top: 2px;
    right: 2px;
    width: 16px;
    height: 16px;
    border-radius: 0;
    background: rgba(0, 0, 0, 0.55);
    color: #fff;
    border: none;
    cursor: pointer;
    font-size: 11px;
    line-height: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 0;
    transition: background 0.15s;
  }

  .thumb-remove:hover {
    background: var(--orange, #f24405);
  }

  .thumb-name {
    display: none;
  }

  .image-thumb.add-slot {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    border: 1.5px dashed var(--line-strong);
    background: var(--surface);
    color: var(--muted);
    transition: border-color 0.15s, color 0.15s, background 0.15s;
    width: 100%;
    height: 100%;
  }

  .image-thumb.add-slot:hover,
  .image-thumb.add-slot.active {
    border-color: var(--teal, #032f40);
    color: var(--teal, #032f40);
    background: var(--teal-soft, #dce8ed);
  }

  .add-icon {
    font-size: clamp(0.9rem, 40cqw, 1.4rem);
    line-height: 1;
    font-weight: 300;
  }

  .image-thumb.add-slot small {
    display: none;
  }

  .file-input {
    display: none;
  }
</style>
