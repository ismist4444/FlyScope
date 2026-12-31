"""对飞控上报的三轴磁场做残差校正，结果为单位球，不改变板载参数。"""
from dataclasses import dataclass
import numpy as np

@dataclass
class Fit:
    offset: np.ndarray
    matrix: np.ndarray
    before: float
    after: float
    coverage: int
    used: int
    n: int

    def apply(self, points):
        return (np.asarray(points)-self.offset) @ self.matrix.T

    def export(self):
        return dict(offset=self.offset.tolist(),matrix=self.matrix.tolist(),count=self.n,
                    kept=self.used,coverage=self.coverage,validation_before=self.before,
                    validation_after=self.after,formula='unit = matrix @ (mag_xyz - offset)',
                    input='PX4 HIGHRES_IMU gauss x 1000, or ArduPilot RAW_IMU fields')

def spread(points):
    radii = np.linalg.norm(points,axis=1)
    return float(100*radii.std()/radii.mean())

def solve(points):
    # 缩放到单位数量级。解 x'Ax + 2b'x = 1 后配方，并取正定平方根。
    lo,hi=np.percentile(points,[1,99],axis=0)
    center=(lo+hi)/2
    scale=np.linalg.norm(hi-lo)/2
    if scale < 1e-8:
        raise ValueError('磁场无变化，请转动机架')
    x,y,z=((points-center)/scale).T
    design=np.column_stack((x*x,y*y,z*z,2*x*y,2*x*z,2*y*z,2*x,2*y,2*z))
    c,_,rank,sv=np.linalg.lstsq(design,np.ones(len(points)),rcond=None)
    if rank<9 or sv[-1]<1e-4*sv[0]:
        raise ValueError('方向不足，需翻转机架并绕不同轴转动')
    a=np.array([[c[0],c[3],c[4]],[c[3],c[1],c[5]],[c[4],c[5],c[2]]])
    o=np.linalg.solve(a,-c[6:])
    factor=1+o@a@o
    if abs(factor)<1e-10:
        raise ValueError('拟合退化，请补采')
    eig,v=np.linalg.eigh(a/factor)
    if not np.isfinite(eig).all() or eig[0]<=0 or eig[-1]>25*eig[0]:
        raise ValueError('未得到可信椭球，请补采不同方向并避开磁干扰')
    return center+scale*o, (v*np.sqrt(eig))@v.T/scale

def fit(points):
    data=np.asarray(points,dtype=float)
    if data.ndim!=2 or data.shape[1]!=3 or len(data)<150 or not np.isfinite(data).all():
        raise ValueError('至少需要 150 帧完整磁场数据')
    # 留出每五帧中的一帧，不参与估计。按空间小格均衡采样，抑制静置堆积。
    test=np.arange(len(data))%5==0
    train=data[~test]
    lo,hi=np.percentile(train,[1,99],axis=0)
    cell=np.linalg.norm(hi-lo)/32
    if cell<1e-8:
        raise ValueError('缺少磁场变化')
    train=train[((train>=lo-4*cell)&(train<=hi+4*cell)).all(axis=1)]
    _,ids=np.unique(np.floor((train-lo)/cell),axis=0,return_index=True)
    sample=train[ids]
    if len(sample)<60:
        raise ValueError('有效方向太少，请继续旋转')
    try:
        for _ in range(3):
            origin,matrix=solve(sample)
            err=abs(np.linalg.norm((sample-origin)@matrix.T,axis=1)-1)
            sample=sample[err<=max(.06,4*np.median(err))]
    except np.linalg.LinAlgError as exc:
        raise ValueError('拟合退化，请补采') from exc
    mapped=(train-origin)@matrix.T
    norm=np.linalg.norm(mapped,axis=1)
    good=abs(norm-1)<.15
    if good.mean()<.85:
        raise ValueError('偏离椭球的点过多，请远离磁干扰后重采')
    unit=mapped[good]/norm[good,None]
    # 用均匀分布的球面探针检查各方向 25° 内是否有样本。
    i=np.arange(100)+.5
    z=1-2*i/100
    phi=i*np.pi*(3-np.sqrt(5))
    r=np.sqrt(1-z*z)
    probes=np.array([r*np.cos(phi),r*np.sin(phi),z])
    coverage=int(((unit[::max(1,len(unit)//6000)]@probes).max(axis=0)>np.cos(np.radians(25))).sum())
    if coverage<85 or np.max(unit,axis=0).min()<.65 or np.min(unit,axis=0).max()>-.65:
        raise ValueError(f'球面覆盖 {coverage}% ，需补采其他方向（门槛 85%）')
    check=data[test]
    corrected=(check-origin)@matrix.T
    if np.max(abs(check))==0 or np.max(abs(corrected))==0:
        raise ValueError('留出数据异常')
    after=spread(corrected)
    if not np.isfinite(after) or after>10 or after>spread(check)+1:
        raise ValueError(f'留出数据波动 {after:.1f}%，请检查磁干扰和方向覆盖')
    return Fit(origin,matrix,spread(check),after,coverage,int(good.sum()),len(data))
