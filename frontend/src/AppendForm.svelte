<script>
  // 기존 위키 문서 수정 폼 — 대상 문서 자동완성, 추가 내용, 지시사항, 이미지
  import ImageFields from "./ImageFields.svelte";

  export let pageTitle;
  export let text;
  export let instruction;
  export let maxAppendText;
  export let maxImages;
  export let submitBusy = false;

  export let suggestions = [];
  export let suggestionsVisible = false;
  export let onTitleInput;
  export let onTitleFocus;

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

  function pickSuggestion(suggestion) {
    pageTitle = suggestion;
    suggestionsVisible = false;
  }
</script>

<form class="tool-panel form-grid" on:submit>
  <label class="full autocomplete">
    <span>대상 위키 문서 *</span>
    <input
      bind:value={pageTitle}
      on:input={onTitleInput}
      on:focus={onTitleFocus}
      type="text"
      required
      autocomplete="off"
      placeholder="문서 제목을 입력하면 자동완성됩니다"
    />
    {#if suggestionsVisible}
      <ul class="suggestions">
        {#each suggestions as suggestion}
          <li>
            <button type="button" on:click={() => pickSuggestion(suggestion)}>{suggestion}</button>
          </li>
        {/each}
      </ul>
    {/if}
    <small>기존에 존재하는 위키 문서를 선택하세요. (본문·틀·분류 등 모든 네임스페이스)</small>
  </label>

  <label class="full">
    <span>추가·반영할 내용 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={text}
      rows="7"
      placeholder="문서에 반영할 새 정보를 적어주세요. 비워 두고 지시사항만으로 기존 문서를 고칠 수도 있습니다."
    ></textarea>
    <small class:over={text.length > maxAppendText}>
      {text.length.toLocaleString()} / {maxAppendText.toLocaleString()}자
    </small>
  </label>

  <label class="full">
    <span>지시사항 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={instruction}
      rows="4"
      placeholder="예: 성능 비교 섹션을 새로 써줘 / 오래된 스펙 문단을 최신 정보로 바꿔줘 / 빈 정보칸을 본문 내용으로 채워줘"
    ></textarea>
  </label>

  <ImageFields
    aiLabel="추가할 이미지"
    {maxImages}
    bind:imageInput
    bind:selectedFiles
    bind:dragActive
    {syncFiles}
    {setDroppedFiles}
    {removeFile}
    bind:repImageInput
    bind:representativeFiles
    bind:repDragActive
    {syncRepresentativeFiles}
    {setDroppedRepresentativeFiles}
    {removeRepresentativeFile}
  />

  <p class="full append-note">
    AI가 기존 문서 전체(본문·인포박스·섹션)를 지시에 맞게 수정합니다. 추가 내용·이미지·지시사항 중
    하나만 있어도 됩니다. 업로드한 대표 사진은 인포박스 사진 필드에 반영되고, 추가 이미지는 갤러리
    섹션으로 붙습니다.
  </p>

  <button class="primary-action" type="submit" disabled={submitBusy}>
    {submitBusy ? "처리 중..." : "문서 수정 시작"}
  </button>
</form>
