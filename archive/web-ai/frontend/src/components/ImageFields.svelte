<script>
  /**
   * AI 전송 이미지 + 대표 사진 입력 한 쌍. 생성·수정 폼이 같은 구성을 쓰고 라벨만 다르다.
   */
  import FileDropzone from "./FileDropzone.svelte";

  let { images = $bindable([]), representative = $bindable([]), max = 4, aiLabel } = $props();
</script>

<div class="image-fields-row full">
  <FileDropzone bind:files={images} {max} label={aiLabel} addLabel="이미지 추가" />
  <FileDropzone bind:files={representative} max={1} label="대표 사진" addLabel="대표 사진" />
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

  .image-fields-row > :global(.image-upload-field) {
    min-width: 0;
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
