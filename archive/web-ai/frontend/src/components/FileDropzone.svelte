<script>
  /**
   * 이미지 선택·드래그앤드롭 입력 — 드롭존 안에 썸네일을 보여 준다.
   * max가 1이면 새 파일이 기존 파일을 바꾼다 (대표 사진).
   */
  import { addFiles } from "../lib/imageFiles.js";

  let { files = $bindable([]), max = 4, label = "이미지", addLabel = "사진 추가" } = $props();

  let input = $state();
  let dragActive = $state(false);
  const slotCount = $derived(files.length + (files.length < max ? 1 : 0));

  // 썸네일 object URL — 목록에서 빠진 파일의 URL은 바로 해제한다
  const previews = new Map();
  function previewUrl(file) {
    if (!previews.has(file)) previews.set(file, URL.createObjectURL(file));
    return previews.get(file);
  }
  $effect(() => {
    const current = new Set(files);
    for (const [file, url] of previews) {
      if (!current.has(file)) {
        URL.revokeObjectURL(url);
        previews.delete(file);
      }
    }
  });
  $effect(() => () => {
    for (const url of previews.values()) URL.revokeObjectURL(url);
    previews.clear();
  });

  function openPicker() {
    input?.click();
  }

  function onPicked() {
    files = addFiles(files, input.files, max);
    input.value = "";
  }

  function onDrop(event) {
    event.preventDefault();
    dragActive = false;
    files = addFiles(files, event.dataTransfer?.files, max);
  }

  function onDragOver(event) {
    event.preventDefault();
    dragActive = true;
  }

  function onKeydown(event) {
    if ((event.key === "Enter" || event.key === " ") && files.length === 0) {
      event.preventDefault();
      openPicker();
    }
  }

  function remove(index) {
    files = files.filter((_, i) => i !== index);
  }
</script>

<div class="image-upload-field">
  <div class="image-upload-header">
    <span>{label}</span>
    <span class="count-badge" class:at-max={files.length >= max}>{files.length}/{max}장</span>
  </div>

  <div
    class="dropzone"
    class:active={dragActive}
    class:has-files={files.length > 0}
    role="button"
    tabindex="0"
    aria-label="{label} — 끌어 놓거나 눌러서 선택"
    onclick={() => files.length === 0 && openPicker()}
    onkeydown={onKeydown}
    ondragenter={onDragOver}
    ondragover={onDragOver}
    ondragleave={() => (dragActive = false)}
    ondrop={onDrop}
  >
    {#if files.length > 0}
      <div class="thumb-grid" data-slots={slotCount}>
        {#each files as file, i (file)}
          <div class="image-thumb">
            <img src={previewUrl(file)} alt={file.name} decoding="async" />
            <button
              type="button"
              class="thumb-remove"
              onclick={(event) => {
                event.stopPropagation();
                remove(i);
              }}
              aria-label="{file.name} 제거">×</button
            >
            <span class="thumb-name" title={file.name}>{file.name}</span>
          </div>
        {/each}

        {#if files.length < max}
          <button
            type="button"
            class="image-thumb add-slot"
            class:active={dragActive}
            aria-label={addLabel}
            onclick={(event) => {
              event.stopPropagation();
              openPicker();
            }}
          >
            <span class="add-icon">+</span>
            <small>{addLabel}</small>
          </button>
        {/if}
      </div>
    {:else if max === 1}
      <div class="dropzone-prompt dropzone-prompt-plus">
        <span class="add-icon" aria-hidden="true">+</span>
      </div>
    {:else}
      <div class="dropzone-prompt">
        <span class="dropzone-prompt-title">이미지를 끌어오거나<br />클릭해서 선택</span>
        <small>최대 {max}장 / JPG, PNG, GIF, WebP</small>
      </div>
    {/if}
  </div>

  <input
    bind:this={input}
    class="file-input"
    type="file"
    accept="image/*"
    multiple={max > 1}
    tabindex="-1"
    aria-hidden="true"
    onchange={onPicked}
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
