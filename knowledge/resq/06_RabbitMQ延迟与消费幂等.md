# ResQ RabbitMQ TTL 死信延迟消息与消费幂等

项目：ResQ；语料版本：resq-4384437-day5-v1。以下描述以固定提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a` 的源码为依据；不是生产运行或性能保证。

## 延迟不是插件实现
ReservationTimeoutMqConfig 使用持久化 DirectExchange 和队列：等待队列设置消息 TTL 与死信交换机、路由键，到期后进入超时消费队列。等待队列与 routing key 按 confirmTimeoutSeconds 生成版本化名称，与预约确认期限共用配置项，默认 600 秒。
## 事务提交后发送与可靠性边界
ReservationTimeoutPublisher 使用 AFTER_COMMIT 的事务事件监听器，只对 PENDING 创建事件发送持久化 JSON 消息。异常捕获后写日志，不能据此宣称有 Outbox、所有消息必达或端到端 exactly-once。到期数据库扫描补偿预约过期，不能扩大成所有 MQ 事件的可靠投递。
## eventId 消费幂等
事件类型 RESERVATION_EXPIRE，eventId 必须等于 reservation-expire- 加 reservationId。消费事务先检查是否过早到达，若仍 PENDING 且未到期返回 NOT_YET_DUE，不插入完成记录。否则插入 mq_consume_record，再调用 expireIfPendingAndDue；两者在事务中。
相同 eventId 的唯一约束冲突在事务退出回滚后被消费者处理；正常返回由 Spring AMQP AUTO 模式 ACK。状态条件更新也阻止重复释放。失败重试和隔离队列不能被描述成无限自动恢复。

## 源码依据 1：ReservationTimeoutConsumeService

来源：`src/main/java/com/resq/service/ReservationTimeoutConsumeService.java`，第 35—67 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```java
@Transactional
    public ConsumeResult consume(ReservationTimeoutEvent event) {

        if (event == null
                || event.reservationId() == null
                || event.reservationId() <= 0
                || !"RESERVATION_EXPIRE".equals(event.eventType())
                || !Objects.equals(
                        event.eventId(),
                        "reservation-expire-" + event.reservationId())) {

            throw new IllegalArgumentException("非法预约超时事件");
        }

        // 过早到达：不记录为已完成事件
        if (reservationMapper.countPendingNotDue(
                event.reservationId()) > 0) {

            return ConsumeResult.NOT_YET_DUE;
        }

        // 相同 eventId 只能成功插入一次
        consumeRecordMapper.insert(event.eventId());

        // 调用现有的业务事务方法
        boolean expired = reservationService
                .expireIfPendingAndDue(event.reservationId());

        return expired
                ? ConsumeResult.EXPIRED
                : ConsumeResult.NO_TRANSITION;
    }
}
```

## 源码依据 2：ReservationTimeoutMqConfig

来源：`src/main/java/com/resq/config/ReservationTimeoutMqConfig.java`，第 43—52 行，提交 `4384437e26c6cdb9231d3b7901abf07ae8a4832a`。

```java
// 根据期限生成不同的等待队列名称
        public String delayQueueName() {
                return DELAY_QUEUE + "." + confirmTimeoutSeconds + "s";
        }

        // 根据期限生成不同的路由键
        public String delayRoutingKey() {
                return DELAY_ROUTING_KEY + "." + confirmTimeoutSeconds + "s";
        }
```
