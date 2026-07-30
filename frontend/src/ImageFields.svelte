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
  label="대표 사진 넣기"
  addLabel="대표 사진"
  syncFiles={syncRepresentativeFiles}
  setDroppedFiles={setDroppedRepresentativeFiles}
  removeFile={removeRepresentativeFile}
/>
