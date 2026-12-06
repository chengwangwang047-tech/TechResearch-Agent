# ResQ Redis 分布式锁与 MySQL 兜底

项目：ResQ；语料版本：resq-4384437-day5-v1。以下描述以固定提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a` 的源码为依据；不是生产运行或性能保证。

## 锁的粒度与调用方式
ReservationLockService.createWithSlotLock 使用 resq:lock:slot: 加 slotId 作为 Redisson 锁键。同一时隙竞争同一把锁，不同 slotId 使用不同锁。tryLock(2, TimeUnit.SECONDS) 等待最多两秒；没有显式指定 leaseTime，不可误读为固定两秒租约。
持锁后调用独立 ReservationService.create，事务由 Spring 代理管理。finally 中只在拿到锁且当前线程持有时解锁；清理异常要保留原始业务异常。
## 分布式锁解决的问题
锁在多实例访问共享时隙时降低并发竞争；它不替代 MySQL 条件更新、事务和唯一索引。即使绕过锁，数据库仍需阻止重复占用。不能声称仅靠锁保证所有故障情况下不超卖。
## 明确的兜底分支
createWithSlotLockOrFallback 只捕获 Redisson RedisConnectionException 与 RedisTimeoutException，转到 createWithoutRedis。普通锁竞争失败抛 ReservationBusyException，不等于 Redis 故障。MySQL 兜底保留 requestId 历史查询及条件更新。

## 源码依据 1：ReservationLockService

来源：`src/main/java/com/resq/service/ReservationLockService.java`，第 54—117 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```java
private Reservation createWithSlotLock(
            Long userId, ReservationCreateDTO dto) {

        String lockKey = "resq:lock:slot:" + dto.getSlotId();

        RLock lock = redissonClient.getLock(lockKey);
        boolean locked = false;
        RuntimeException primaryFailure = null;

        try {
            locked = lock.tryLock(2, TimeUnit.SECONDS);

            if (!locked) {
                throw new ReservationBusyException(
                        "预约繁忙，请稍后重试");
            }

            try {
                return reservationService.create(userId, dto);

            } catch (DuplicateKeyException e) {

                // 此时事务代理已经完成回滚
                Reservation existing = reservationService.findExistingForRetry(
                        userId, dto);

                if (existing != null) {
                    return existing;
                }

                throw e;
            }

        } catch (InterruptedException e) {

            Thread.currentThread().interrupt();

            throw new ReservationBusyException(
                    "等待预约锁时被中断", e);

        } catch (RuntimeException e) {
            primaryFailure = e;
            throw e;
        } finally {
            if (locked) {
                try {
                    if (lock.isHeldByCurrentThread()) {
                        lock.unlock();
                    }
                } catch (RuntimeException cleanupFailure) {
                    if (primaryFailure == null) {
                        // Preserve the existing MySQL recovery path after an uncertain success.
                        throw cleanupFailure;
                    }
                    if (primaryFailure != cleanupFailure) {
                        primaryFailure.addSuppressed(cleanupFailure);
                    }
                    log.warn("预约锁清理失败，已保留原异常，slotId={}", dto.getSlotId());
                }
            }
        }
    }
```
