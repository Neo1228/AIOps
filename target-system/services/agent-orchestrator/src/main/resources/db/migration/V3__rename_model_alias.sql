-- 모델 별칭 이름 변경 (aip-chat-* → aiops-chat-*, 명명 명세 D).
-- V2 시드의 값을 갱신한다. 이미 적용된 V2는 체크섬 때문에 수정하지 않는다.
UPDATE agent_definition SET model = 'aiops-chat-small' WHERE model = 'aip-chat-small';
UPDATE agent_definition SET model = 'aiops-chat-large' WHERE model = 'aip-chat-large';
