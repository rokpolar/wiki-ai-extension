<script>
  // 새 위키 문서 생성 폼 — 틀 선택, 제목, 텍스트, 이미지
  import ImageFields from "./ImageFields.svelte";
  import { CUSTOM_TEMPLATE_VALUE, templateHint, templatesBySource } from "./lib/templates.js";

  export let templates = [];
  export let templateName;
  export let templateCustom;
  export let pageTitle;
  export let text;
  export let maxText;
  export let maxImages;
  export let submitBusy = false;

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

  $: wikiTemplates = templatesBySource(templates, "wiki");
  $: localTemplates = templatesBySource(templates, "local");
  $: templateNote =
    templateName === CUSTOM_TEMPLATE_VALUE
      ? "위키에 없는 틀 이름을 직접 입력할 수 있습니다."
      : templateHint(templates, templateName);
</script>

<form class="tool-panel form-grid" on:submit>
  <div class="form-row-pair">
    <label class="form-field-template">
      <div class="form-field-label-head form-field-template-head">
        <span>적용할 틀 *</span>
        <small>{templateNote}</small>
      </div>
      <select bind:value={templateName} class:placeholder-value={!templateName} required>
        <option value="">틀을 선택하세요</option>
        {#if wikiTemplates.length}
          <optgroup label="미디어위키 틀">
            {#each wikiTemplates as template}
              <option value={template.name}>{template.name}</option>
            {/each}
          </optgroup>
        {/if}
        {#if localTemplates.length}
          <optgroup label="로컬 스키마">
            {#each localTemplates as template}
              <option value={template.name}>{template.name}</option>
            {/each}
          </optgroup>
        {/if}
        <option value={CUSTOM_TEMPLATE_VALUE}>직접 입력...</option>
      </select>
    </label>

    <label class="form-field-title">
      <div class="form-field-label-head">
        <span>위키 문서 제목 *</span>
        <small>이 제목으로 위키 페이지가 생성됩니다.</small>
      </div>
      <input bind:value={pageTitle} type="text" required placeholder="저장할 미디어위키 문서의 제목" />
    </label>
  </div>

  {#if templateName === CUSTOM_TEMPLATE_VALUE}
    <label class="full">
      <span>틀 이름 직접 입력 *</span>
      <input bind:value={templateCustom} type="text" placeholder="틀 이름" required />
    </label>
  {/if}

  <label class="full form-field-source-text">
    <div class="form-field-label-head">
      <span>텍스트 정보</span>
      <small class:over={text.length > maxText}>
        {text.length.toLocaleString()} / {maxText.toLocaleString()}자
      </small>
    </div>
    <textarea
      bind:value={text}
      rows="8"
      placeholder="제품·인물·대상에 대한 설명을 적어주세요. AI 전송 이미지와 함께 분석됩니다."
    ></textarea>
  </label>

  <ImageFields
    aiLabel="AI에 전송할 이미지"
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

  <button class="primary-action" type="submit" disabled={submitBusy}>
    {submitBusy ? "처리 중..." : "문서 생성 시작"}
  </button>
</form>
