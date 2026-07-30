<script>
  // 디시인사이드 글을 위키 문서로 불러오는 폼 (운영자 전용)
  export let url;
  export let templateName;
  export let pageTitle;
  export let instruction;
  export let templates = [];
  export let submitBusy = false;
</script>

<form class="tool-panel form-grid" on:submit>
  <label class="full">
    <span>디시 글 URL *</span>
    <input
      bind:value={url}
      type="url"
      required
      placeholder="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743"
    />
    <small> DCinside 게시글의 URL을 지원합니다.</small>
  </label>

  <label>
    <span>틀 *</span>
    <select bind:value={templateName} required>
      <option value="" disabled>틀을 선택하세요</option>
      {#each templates as template}
        <option value={template.name}>
          {template.name}{template.source === "wiki" ? "" : " (로컬)"}
        </option>
      {/each}
    </select>
    <small>문서 주제에 맞는 틀을 지정합니다. (예: GPU)</small>
  </label>

  <label>
    <span>위키 문서 제목 *</span>
    <input
      bind:value={pageTitle}
      type="text"
      required
      placeholder="예: ASUS PROART 지포스 RTX5090 OC D7 32GB"
    />
    <small>커뮤니티 글 제목이 아니라, 만들 위키 문서의 주제를 입력합니다.</small>
  </label>

  <label class="full">
    <span>추가 지시</span>
    <textarea
      bind:value={instruction}
      rows="4"
      placeholder="예: 비교 결과를 wikitable로 정리해줘"
    ></textarea>
  </label>

  <button class="primary-action" type="submit" disabled={submitBusy}>
    {submitBusy ? "처리 중..." : "import 시작"}
  </button>
</form>
