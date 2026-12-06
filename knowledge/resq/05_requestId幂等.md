# ResQ requestId 幂等机制与 Redis 请求状态

项目：ResQ；语料版本：resq-4384437-day5-v1。以下描述以固定提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a` 的源码为依据；不是生产运行或性能保证。

## requestId 的身份与最终依据
requestId 非空且最长 100 字符。ReservationService.findExistingForRetry 查 MySQL，已有记录仅在 userId 与 slotId 都一致时复用；不同用户或时隙复用同一 requestId 抛冲突。数据库 request_id 唯一约束是最终幂等依据，Redis SUCCESS 不是唯一真相。
## Redis PROCESSING 与 SUCCESS
ReservationRequestStateStore 的键是 request:requestId。PROCESSING 值包含 ownerToken、userId、slotId，SET NX 登记，TTL 为三分钟。SUCCESS 值包含 reservationId、userId、slotId，TTL 为二十四小时。ownerToken 是每次处理生成的 UUID。
## 所有者校验与结果不确定
markSuccess 和 releaseProcessing 使用 Lua 比较完整 PROCESSING 值，匹配当前所有者后才设置 SUCCESS 或删除。MySQL 可能已经提交时要先回查，不能盲目删除 PROCESSING 或直接重复创建；无法确认时保留原异常与 TTL。
重复键异常处理在 ReservationService 事务代理退出并完成回滚后回查历史，避免在已经失败的事务内假装恢复。

## 源码依据 1：ReservationService

来源：`src/main/java/com/resq/service/ReservationService.java`，第 129—149 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```java
public Reservation findExistingForRetry(
            Long authenticatedUserId,
            ReservationCreateDTO dto) {

        Reservation existing = reservationMapper.findByRequestId(dto.getRequestId());

        if (existing == null) {
            return null;
        }

        if (!authenticatedUserId.equals(existing.getUserId())
                || !dto.getSlotId().equals(existing.getSlotId())) {

            throw new ReservationConflictException(
                    "requestId 已用于其他预约操作");
        }

        return existing;
    }
```

## 源码依据 2：ReservationRequestStateStore

来源：`src/main/java/com/resq/cache/ReservationRequestStateStore.java`，第 62—91 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```java
// 3. 只有当前所有者才能改成 SUCCESS
    private static final DefaultRedisScript<Long> SUCCESS_SCRIPT = new DefaultRedisScript<>(
            "if redis.call('GET', KEYS[1]) == ARGV[1] then "
                    + "redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3]); "
                    + "return 1 else return 0 end",
            Long.class);

    public boolean markSuccess(
            String requestId,
            Long userId,
            Long slotId,
            String ownerToken,
            Long reservationId) {

        String expected = processingValue(userId, slotId, ownerToken);

        String successValue = "SUCCESS|" + reservationId
                + "|" + userId
                + "|" + slotId;

        Long result = redisTemplate.execute(
                SUCCESS_SCRIPT,
                List.of(key(requestId)),
                expected,
                successValue,
                String.valueOf(SUCCESS_TTL.getSeconds()));

        return Long.valueOf(1L).equals(result);
    }
```
