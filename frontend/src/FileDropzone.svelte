<script>
  // 이미지 선택·드래그앤드롭 UI (부모의 syncFiles/setDroppedFiles로 파일 연동)
  export let imageInput;
  export let selectedFiles = [];
  export let dragActive = false;
  export let maxImages = 4;
  export let syncFiles;
  export let setDroppedFiles;
</script>

<label class="full file-field">
  <span>이미지</span>
  <input
    bind:this={imageInput}
    class="file-input"
    type="file"
    accept="image/*"
    multiple
    on:change={syncFiles}
  />
  <button
    class:active={dragActive}
    class="dropzone"
    type="button"
    on:click={() => imageInput?.click()}
    on:dragenter={(event) => { event.preventDefault(); dragActive = true; }}
    on:dragover={(event) => { event.preventDefault(); dragActive = true; }}
    on:dragleave={(event) => { event.preventDefault(); dragActive = false; }}
    on:drop={(event) => { event.preventDefault(); dragActive = false; setDroppedFiles(event.dataTransfer.files); }}
  >
    <strong>이미지를 끌어오거나 클릭해서 선택</strong>
    <small>최대 {maxImages}장 · JPG, PNG, GIF, WebP 지원</small>
    {#if selectedFiles.length}
      <span class="file-chips">
        {#each selectedFiles.slice(0, 6) as file}
          <span>{file.name}</span>
        {/each}
        {#if selectedFiles.length > 6}
          <span>외 {selectedFiles.length - 6}개</span>
        {/if}
      </span>
    {/if}
  </button>
</label>
