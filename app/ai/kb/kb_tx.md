---
id: KB-TX
title: 事务隔离与并发扣减规范
---

## 原子条件更新

库存扣减最简洁的正确做法是把“判断库存是否充足”和“扣减”放进同一条 SQL 原子完成：UPDATE inventory SET stock = stock - :qty WHERE sku_id = :sku_id AND stock >= :qty。库存不足时影响行数为 0，天然避免超卖，无需应用层判断。

## 悲观锁与 BEGIN IMMEDIATE

悲观锁在事务开始时即申请写锁（MySQL 的 SELECT ... FOR UPDATE，SQLite 的 BEGIN IMMEDIATE），串行化同一商品的扣减，一致性强。代价是持锁期间其他请求排队等待，吞吐下降；持锁时间越长、并发越高，越容易触发锁等待超时。

## 乐观锁与版本号重试

乐观锁先读取库存与 version，更新时带上版本条件 version = :version_before 并令 version = version + 1。若版本号已被其他请求修改，影响行数为 0，需要重新读取并重试。并发冲突高时会出现较多重试，必须配置最大重试次数与退避时间，避免重试风暴。

## 丢失更新与先读后写

应用层先 SELECT 库存、在内存中计算 stock - qty，再用快照值回写（SET stock = :stock_before - :qty），在并发下会丢失更新：多个请求读到同一份旧库存，互相覆盖，最终成功下单数大于实际扣减量，造成超卖。这种“先读后写”必须放入带锁事务或改为原子条件更新。

## 事务模式与锁冲突

SQLite 中 BEGIN DEFERRED 默认延迟加锁，读事务升级为写事务时若其他连接已提交写入，可能直接返回 SQLITE_BUSY（类似死锁）；BEGIN IMMEDIATE 一开始就获取写锁，在 busy_timeout 内等待而不是立即失败。高并发下应结合 busy_timeout、重试次数与退避时间做稳定性设计。库存条件写成 stock > :qty 会在剩余库存刚好等于购买量时拒绝最后一单，属于边界错误，应使用 >=。

## 幂等与重试

任何失败重试都必须保证幂等：同一个 order_id 只能扣减一次库存。重试只应对锁冲突、版本冲突等可恢复错误进行；语法错误、条件错误不应重试。
