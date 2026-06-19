<script>
  // 이미지 선택·드래그앤드롭 UI — 썸네일 그리드 + 누적 추가 + 개별 삭제 지원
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
</script>

<div class="image-upload-field full">
  <div class="image-upload-header">
    <span>{label}</span>
    <span class="count-badge" class:at-max={selectedFiles.length >= maxImages}>
      {selectedFiles.length}/{maxImages}장
    </span>
  </div>

  <div class="thumb-grid">
    {#each selectedFiles as file, i (file.name + "_" + file.size)}
      <div class="image-thumb">
        <img src={previewUrl(file)} alt={file.name} />
        <button
          type="button"
          class="thumb-remove"
          on:click={() => removeFile(i)}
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
        on:click={() => imageInput?.click()}
        on:dragenter={(e) => { e.preventDefault(); dragActive = true; }}
        on:dragover={(e) => { e.preventDefault(); dragActive = true; }}
        on:dragleave={(e) => { e.preventDefault(); dragActive = false; }}
        on:drop={(e) => { e.preventDefault(); dragActive = false; setDroppedFiles(e.dataTransfer.files); }}
      >
        <span class="add-icon">+</span>
        <small>{selectedFiles.length === 0 ? addLabel : "더 추가"}</small>
      </button>
    {/if}
  </div>

  {#if selectedFiles.length === 0}
    <button
      class="dropzone"
      class:active={dragActive}
      type="button"
      on:click={() => imageInput?.click()}
      on:dragenter={(e) => { e.preventDefault(); dragActive = true; }}
      on:dragover={(e) => { e.preventDefault(); dragActive = true; }}
      on:dragleave={(e) => { e.preventDefault(); dragActive = false; }}
      on:drop={(e) => { e.preventDefault(); dragActive = false; setDroppedFiles(e.dataTransfer.files); }}
    >
      <strong>이미지를 끌어오거나 클릭해서 선택</strong>
      <small>최대 {maxImages}장 / JPG, PNG, GIF, WebP</small>
    </button>
  {/if}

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
  }

  .image-upload-header {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.875rem;
    font-weight: 500;
    color: var(--text);
  }

  .count-badge {
    padding: 0.1rem 0.45rem;
    border-radius: 99px;
    background: var(--surface-soft);
    color: var(--muted);
    font-size: 0.72rem;
    font-weight: 600;
    transition: background 0.2s, color 0.2s;
  }

  .count-badge.at-max {
    background: var(--orange, #f24405);
    color: #fff;
  }

  .thumb-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .image-thumb {
    position: relative;
    width: 84px;
    height: 84px;
    border-radius: 7px;
    overflow: hidden;
    border: 1px solid var(--line);
    background: var(--surface-soft);
    flex-shrink: 0;
  }

  .image-thumb img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }

  .thumb-remove {
    position: absolute;
    top: 3px;
    right: 3px;
    width: 20px;
    height: 20px;
    border-radius: 50%;
    background: rgba(0, 0, 0, 0.55);
    color: #fff;
    border: none;
    cursor: pointer;
    font-size: 13px;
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
    position: absolute;
    bottom: 0;
    left: 0;
    right: 0;
    background: rgba(0, 0, 0, 0.5);
    color: #fff;
    font-size: 9px;
    padding: 2px 5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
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
    width: 84px;
    height: 84px;
  }

  .image-thumb.add-slot:hover,
  .image-thumb.add-slot.active {
    border-color: var(--teal, #032f40);
    color: var(--teal, #032f40);
    background: var(--teal-soft, #dce8ed);
  }

  .add-icon {
    font-size: 1.6rem;
    line-height: 1;
    font-weight: 300;
  }

  .image-thumb.add-slot small {
    font-size: 0.65rem;
    margin-top: 2px;
  }

  .file-input {
    display: none;
  }
</style>
