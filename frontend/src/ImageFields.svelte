<script>
  /**
   * AI 전송 이미지 + 대표 사진 입력 한 쌍.
   *
   * 생성 폼과 수정 폼이 같은 구성을 쓰고 라벨만 다르다.
   */
  import FileDropzone from "./FileDropzone.svelte";

  export let aiLabel;
  export let maxImages;

  export let imageInput;
  export let selectedFiles;
  export let dragActive;
  export let syncFiles;
  export let setDroppedFiles;
  export let removeFile;

  export let repImageInput;
  export let representativeFiles;
  export let repDragActive;
  export let syncRepresentativeFiles;
  export let setDroppedRepresentativeFiles;
  export let removeRepresentativeFile;
</script>

<div class="image-fields-row full">
  <FileDropzone
    bind:imageInput
    bind:selectedFiles
    bind:dragActive
    {maxImages}
    label={aiLabel}
    addLabel="이미지 추가"
    {syncFiles}
    {setDroppedFiles}
    {removeFile}
  />

  <FileDropzone
    bind:imageInput={repImageInput}
    bind:selectedFiles={representativeFiles}
    bind:dragActive={repDragActive}
    maxImages={1}
    label="대표 사진"
    addLabel="대표 사진"
    syncFiles={syncRepresentativeFiles}
    setDroppedFiles={setDroppedRepresentativeFiles}
    removeFile={removeRepresentativeFile}
  />
</div>

<style>
  .image-fields-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 120px;
    gap: 16px;
    align-items: stretch;
    width: 100%;
    box-sizing: border-box;
  }

  .image-fields-row > :global(.image-upload-field:first-child) {
    min-width: 0;
  }

  .image-fields-row > :global(.image-upload-field:last-child) {
    min-width: 0;
    width: 100%;
    margin-right: 0;
  }

  .image-fields-row > :global(.image-upload-field) {
    gap: 8px;
  }

  .image-fields-row > :global(.image-upload-field .image-upload-header) {
    min-height: 22px;
    font-size: clamp(0.68rem, 2.4vw + 0.4rem, 0.875rem);
  }

  .image-fields-row > :global(.image-upload-field .dropzone) {
    flex: 0 0 109px;
    height: 109px;
    min-height: 109px;
    max-height: 109px;
  }

  @media (max-width: 860px) and (orientation: portrait) {
    .image-fields-row {
      grid-template-columns: minmax(0, 1fr) 110px;
      gap: 8px;
    }
  }
</style>
