# ResQ MySQL 事务、时隙条件更新与状态流转

项目：ResQ；语料版本：resq-4384437-day5-v1。以下描述以固定提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a` 的源码为依据；不是生产运行或性能保证。

## 原子抢占时隙
ResQ 按时隙状态抢占资源，不是一个总库存数字。reserveSlotIfAvailable 执行 UPDATE resource_slot SET status='RESERVED' WHERE id=slotId AND status='AVAILABLE' AND slot_end > NOW(3)。影响行数必须等于 1，否则预约冲突。
## 同一个数据库事务
ReservationService.create 标记 @Transactional，抢占时隙与插入 PENDING 预约在同一事务内。插入失败或没有回填主键抛异常，回滚抢占。应用事件与缓存失效登记发生在该业务链路中，但 Redis/MQ 发送与 MySQL 不是一个原子提交。
## 释放必须基于本次状态转换成功
cancel 仅当本人 PENDING -> CANCELLED 成功才释放 RESERVED 时隙。expireIfPendingAndDue 仅当 PENDING -> EXPIRED 成功才释放。释放更新行数不为 1 抛异常回滚，不能在重复取消时释放新预约的资源。
## 时隙与预约状态不同
时隙 AVAILABLE -> RESERVED，取消或过期成功后 RESERVED -> AVAILABLE。预约 PENDING -> CONFIRMED/CANCELLED/EXPIRED。确认预约不释放时隙，历史预约记录保留，不能给历史全部 slot_id 加简单唯一约束。

## 源码依据 1：ReservationMapper

来源：`src/main/resources/mapper/ReservationMapper.xml`，第 37—44 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```xml
<!-- TODO(D13-CONFLICT): reserveSlotIfAvailable，原子地 AVAILABLE -> RESERVED。 -->
     <update id="reserveSlotIfAvailable"> UPDATE resource_slot SET status = 'RESERVED' WHERE id =
          #{slotId} AND status = 'AVAILABLE' AND slot_end &gt; NOW(3) </update>
     <!-- TODO(D13-CANCEL): releaseReservedSlot，RESERVED -> AVAILABLE；
         Service 必须先成功取消所属预约，重复取消不得释放新预约的时隙。 -->
     <update id="releaseReservedSlot"> UPDATE resource_slot SET status = 'AVAILABLE' WHERE id =
          #{slotId} AND status = 'RESERVED' </update>
```
